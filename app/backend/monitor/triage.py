"""Triagem automática de e-mails: lido, demanda ou decisão — com aprendizado.

O fluxo que o Marcos pediu (2026-12-13): a informação chega, o Monitor
filtra e organiza sozinho.

- E-mail sem ação necessária: marcado como lido no Monitor e, se a opção
  estiver ligada (padrão ligado), também no servidor (flag \\Seen no
  IMAP, reversível). Nunca apaga, nunca move.
- E-mail que exige ação: demanda criada automaticamente na frente da
  conta, com origem visível (remetente/assunto) e sem duplicar.
- Incerto (importante sem ação clara, confiança baixa, prazo ambíguo):
  card de decisão (sugestão), sem marcar como lido.
- Feedback em cada demanda automática ("urgente", "não é urgente",
  "não é demanda", "não replicar assim") vira regra aprendida local
  (remetente/domínio/padrão de assunto) que suprime ou rebaixa as
  próximas semelhantes. Regras são visíveis e removíveis.

A análise provisória (só regras, Qwen ainda não rodou) só marca como
lido o que é claramente informativo/publicidade; o resto espera a
análise completa para não esconder e-mail importante.
"""
import re
import threading
from datetime import date, timedelta
from email.utils import parseaddr

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from . import forms, mail, reminders
from .deadlines import fold
from .models import (Demand, Email, EmailAccount, EmailAnalysis, Event,
                     Setting, Suggestion, TriageLog, TriageRule, as_utc, now)

_lock = threading.Lock()
FINAL = ('lido', 'demanda', 'decisao', 'suprimido')
VERDICTS = ('urgente', 'nao_urgente', 'nao_demanda', 'nao_replicar')


def _setting(db: Session, key: str, default: str) -> str:
    item = db.get(Setting, key)
    return item.value if item else default


def auto_enabled(db: Session) -> bool:
    return _setting(db, 'triage_auto', 'true') == 'true'


def mark_imap_enabled(db: Session) -> bool:
    return _setting(db, 'triage_mark_imap', 'true') == 'true'


def sender_address(sender: str) -> str:
    return parseaddr(sender or '')[1].lower().strip()


def sender_domain(sender: str) -> str:
    address = sender_address(sender)
    return address.split('@', 1)[1] if '@' in address else ''


def subject_pattern(subject: str) -> str:
    """Padrão de assunto comparável: sem acento/caixa/números/pontuação."""
    text = fold(subject or '')
    text = re.sub(r'\b(re|enc|fwd|res)\s*:\s*', '', text)
    text = re.sub(r'\d+', '#', text)
    text = re.sub(r'[^a-z# ]+', ' ', text)
    return ' '.join(text.split())[:120]


def matching_rule(db: Session, message: Email, front_id: int) -> TriageRule | None:
    address, domain = sender_address(message.sender), sender_domain(message.sender)
    pattern = subject_pattern(message.subject)
    rules = db.exec(select(TriageRule).where(TriageRule.active == True)  # noqa: E712
                    .order_by(TriageRule.id.desc())).all()
    # Suprimir vence priorizar/rebaixar; remetente exato vence domínio.
    for kind in ('suprimir', 'priorizar', 'rebaixar'):
        for rule in rules:
            if rule.kind != kind:
                continue
            if rule.front_id and rule.front_id != front_id:
                continue
            if rule.match_type == 'remetente' and rule.pattern == address:
                return rule
            if rule.match_type == 'dominio' and rule.pattern == domain:
                return rule
            if rule.match_type == 'dominio_assunto':
                rule_domain, _, rule_subject = rule.pattern.partition('|')
                if rule_domain == domain and rule_subject and (
                        rule_subject == pattern or rule_subject in pattern
                        or pattern in rule_subject):
                    return rule
    return None


def _log(db, message, action, detail='', demand_id=None, rule_id=None):
    db.add(TriageLog(email_id=message.id, action=action, detail=detail[:300],
                     demand_id=demand_id, rule_id=rule_id))


def _mark_read(db, message, status, detail, rule_id=None):
    message.monitor_read = True
    message.read_at = now()
    message.triage_status = status
    db.add(message)
    _log(db, message, 'suprimido' if status == 'suprimido' else 'lido',
         detail, rule_id=rule_id)
    # Sugestão pendente do mesmo e-mail não faz mais sentido.
    for item in db.exec(select(Suggestion).where(
            Suggestion.email_id == message.id,
            Suggestion.status == 'pendente')).all():
        item.status = 'descartada'
        db.add(item)


def _create_demand(db, message, analysis, account, priority):
    existing = db.exec(select(Demand).where(
        Demand.origin_ref == f'email:{message.id}')).first()
    if existing:
        return existing, False
    duplicate = forms.demand_for_email(db, message, account.front_id)
    if duplicate:
        return duplicate, False
    title = (analysis.acao_sugerida or message.subject or 'Responder e-mail')[:200]
    demand = Demand(
        title=title, front_id=account.front_id, contact=message.sender[:200],
        channel='email', origin_kind='email', priority=priority,
        due=analysis.prazo_iso, summary=(analysis.resumo or '')[:6000],
        next_action=(analysis.acao_sugerida or '')[:2000],
        origin_ref=f'email:{message.id}', created_by='triagem')
    db.add(demand)
    db.flush()
    db.add(Event(demand_id=demand.id, description=(
        f'Demanda criada automaticamente pela triagem do e-mail de '
        f'{message.sender} — “{message.subject}”.')))
    reminders.link_demand(db, demand)
    for item in db.exec(select(Suggestion).where(
            Suggestion.email_id == message.id,
            Suggestion.status == 'pendente')).all():
        item.status, item.demand_id = 'aceita', demand.id
        db.add(item)
    return demand, True


def _decision(db, message, analysis, account, detail):
    """Incerto: card de decisão, e-mail continua não lido."""
    existing = db.exec(select(Suggestion).where(
        Suggestion.email_id == message.id)).first()
    if existing:
        if existing.status in ('pendente', 'retirada'):
            existing.status = 'pendente'
            existing.title = (analysis.acao_sugerida or message.subject)[:200]
            existing.summary = analysis.resumo
            existing.due = analysis.prazo_iso
            db.add(existing)
    else:
        db.add(Suggestion(
            email_id=message.id, front_id=account.front_id,
            title=(analysis.acao_sugerida or message.subject)[:200],
            contact=message.sender[:200], summary=analysis.resumo,
            due=analysis.prazo_iso))
    message.triage_status = 'decisao'
    db.add(message)
    _log(db, message, 'decisao', detail)


def process_email(db: Session, message: Email) -> str:
    """Decide um e-mail já analisado. Devolve a ação tomada (ou 'espera')."""
    if message.triage_status in FINAL:
        return 'ja_feito'
    account = db.get(EmailAccount, message.account_id)
    analysis = db.get(EmailAnalysis, message.id)
    if not account or not analysis:
        return 'espera'
    if not auto_enabled(db):
        return 'desligado'
    rule = matching_rule(db, message, account.front_id)
    if rule:
        rule.hits += 1
        db.add(rule)
    importance = analysis.importancia
    if analysis.correcao == 'nao_importante':
        importance = 'info'
    elif analysis.correcao == 'importante' and importance == 'info':
        importance = 'importante'

    if rule and rule.kind == 'suprimir':
        _mark_read(db, message, 'suprimido',
                   f'Regra aprendida suprimiu a demanda ({rule.match_type}: {rule.pattern}).',
                   rule_id=rule.id)
        return 'suprimido'

    wants_demand = importance == 'acao' or (
        importance == 'importante' and analysis.criar_demanda
        and analysis.confianca >= 0.6)
    if wants_demand:
        urgent = bool(rule and rule.kind == 'priorizar') or (
            analysis.prazo_iso is not None
            and analysis.prazo_iso <= date.today() + timedelta(days=2)
            and not (rule and rule.kind == 'rebaixar'))
        demand, created = _create_demand(
            db, message, analysis, account, 'alta' if urgent else 'normal')
        message.triage_status = 'demanda'
        # Demanda criada = e-mail tratado: sai da caixa de não lidos,
        # mas a origem fica visível na demanda e no log.
        message.monitor_read = True
        message.read_at = now()
        db.add(message)
        _log(db, message, 'demanda',
             ('Demanda criada automaticamente.' if created
              else 'Já havia demanda deste e-mail; sem duplicar.'),
             demand_id=demand.id, rule_id=rule.id if rule else None)
        if rule and rule.kind == 'rebaixar':
            _log(db, message, 'rebaixado',
                 'Regra aprendida: demanda sem urgência.', demand_id=demand.id,
                 rule_id=rule.id)
        return 'demanda'

    if importance == 'info' or analysis.categoria == 'publicidade':
        if analysis.provisional and not message.bulk \
                and analysis.categoria != 'publicidade':
            return 'espera'  # espera a Qwen antes de esconder
        _mark_read(db, message, 'lido',
                   'Sem ação necessária: marcado como lido.')
        return 'lido'

    if analysis.provisional:
        return 'espera'  # revisar/importante provisório espera a análise
    _decision(db, message, analysis, account,
              'Incerto: card de decisão, sem marcar como lido.')
    return 'decisao'


def flush_imap(engine, vault, connector=mail.connect) -> int:
    """Aplica \\Seen no servidor para o que a triagem marcou como lido."""
    with Session(engine) as db:
        if not mark_imap_enabled(db):
            return 0
        pending = db.exec(select(TriageLog).where(
            TriageLog.action.in_(('lido', 'suprimido', 'demanda')),
            TriageLog.imap_marked == False)).all()  # noqa: E712
        by_account: dict[int, list[tuple[TriageLog, Email]]] = {}
        for log in pending:
            message = db.get(Email, log.email_id)
            if message and message.uid and not message.imap_seen:
                by_account.setdefault(message.account_id, []).append((log, message))
            elif message and message.imap_seen:
                log.imap_marked = True
                db.add(log)
        db.commit()
        marked = 0
        for account_id, rows in by_account.items():
            account = db.get(EmailAccount, account_id)
            password = vault.get(account.keyring_ref) if account else None
            if not account or not password:
                continue
            try:
                mail.set_seen(account.host, account.port, account.username,
                              password, [m.uid for _, m in rows], True, connector)
            except mail.MailError as error:
                for log, _ in rows:
                    _log(db, db.get(Email, log.email_id), 'erro_imap', str(error))
                db.commit()
                continue
            for log, message in rows:
                log.imap_marked = True
                message.imap_seen = True
                if '\\Seen' not in (message.flags or ''):
                    message.flags = f'{message.flags} \\Seen'.strip()
                db.add_all([log, message])
                marked += 1
            db.commit()
        return marked


def run_pending(engine, vault=None, connector=mail.connect, limit=300) -> dict:
    """Roda a triagem nos e-mails ainda não decididos e aplica o IMAP."""
    counts: dict[str, int] = {}
    if not _lock.acquire(blocking=False):
        return counts
    try:
        with Session(engine) as db:
            if not auto_enabled(db):
                return {'desligado': 1}
            messages = db.exec(select(Email).where(
                Email.triage_status.in_(('', 'pendente')))
                .order_by(Email.id).limit(limit)).all()
            for message in messages:
                action = process_email(db, message)
                counts[action] = counts.get(action, 0) + 1
            db.commit()
        if vault is not None:
            counts['imap'] = flush_imap(engine, vault, connector)
        return counts
    finally:
        _lock.release()


def undo_read(engine, vault, email_id: int, connector=mail.connect) -> bool:
    """Desfaz o 'lido' da triagem no Monitor e no servidor."""
    with Session(engine) as db:
        message = db.get(Email, email_id)
        if not message:
            return False
        account = db.get(EmailAccount, message.account_id)
        account_data = (account.host, account.port, account.username,
                        account.keyring_ref) if account else None
        was_seen = message.imap_seen
        message.monitor_read = False
        message.read_at = None
        message.triage_status = 'pendente'
        message.imap_seen = False
        db.add(message)
        _log(db, message, 'desfeito', 'Leitura desfeita pelo usuário.')
        db.commit()
        uid = message.uid
    if was_seen and vault is not None and account_data:
        host, port, username, keyring_ref = account_data
        password = vault.get(keyring_ref)
        if password and uid:
            try:
                mail.set_seen(host, port, username, password, [uid], False,
                              connector)
            except mail.MailError:
                pass  # o Monitor já desfez; o servidor fica para a próxima
    return True


def apply_feedback(db: Session, demand: Demand, verdict: str) -> TriageRule | None:
    """Feedback numa demanda automática vira regra aprendida."""
    if verdict not in VERDICTS:
        raise ValueError('Feedback desconhecido.')
    demand.feedback = verdict
    db.add(demand)
    message = None
    if demand.origin_ref.startswith('email:'):
        try:
            message = db.get(Email, int(demand.origin_ref.split(':')[1]))
        except ValueError:
            message = None
    sender = message.sender if message else demand.contact
    address, domain = sender_address(sender), sender_domain(sender)
    subject = message.subject if message else demand.title
    rule = None
    if demand.origin_kind == 'agenda' or demand.origin_ref.startswith('agenda:'):
        # Demanda de preparação da agenda: aprende por categoria/padrão.
        parts = demand.origin_ref.split(':')
        category = parts[1] if len(parts) > 2 else 'geral'
        title = demand.title.split(': ', 1)[-1]
        if verdict == 'urgente':
            demand.priority = 'alta'
            rule = TriageRule(kind='priorizar', match_type='agenda_categoria',
                              pattern=category, front_id=demand.front_id,
                              source_demand_id=demand.id)
        elif verdict == 'nao_urgente':
            demand.priority = 'normal'
            rule = TriageRule(kind='rebaixar', match_type='agenda_categoria',
                              pattern=category, front_id=demand.front_id,
                              source_demand_id=demand.id)
        elif verdict == 'nao_demanda':
            demand.stage = 'perdido'
            rule = TriageRule(kind='suprimir', match_type='agenda_categoria',
                              pattern=category, front_id=demand.front_id,
                              source_demand_id=demand.id)
        elif verdict == 'nao_replicar':
            demand.stage = 'perdido'
            rule = TriageRule(kind='suprimir', match_type='agenda_padrao',
                              pattern=subject_pattern(title),
                              front_id=demand.front_id,
                              source_demand_id=demand.id)
        if rule:
            existing = db.exec(select(TriageRule).where(
                TriageRule.kind == rule.kind,
                TriageRule.match_type == rule.match_type,
                TriageRule.pattern == rule.pattern,
                TriageRule.active == True)).first()  # noqa: E712
            if existing:
                rule = existing
            else:
                db.add(rule)
                db.flush()
        labels = {'urgente': 'Urgente', 'nao_urgente': 'Não é urgente',
                  'nao_demanda': 'Não é demanda',
                  'nao_replicar': 'Não replicar assim'}
        db.add(Event(demand_id=demand.id, description=(
            f'Feedback do usuário: {labels[verdict]}.'
            + (f' Regra aprendida: {rule.kind} ({rule.match_type}: {rule.pattern}).'
               if rule else ''))))
        db.add(demand)
        return rule
    if verdict == 'urgente':
        demand.priority = 'alta'
        if address:
            rule = TriageRule(kind='priorizar', match_type='remetente',
                              pattern=address, front_id=demand.front_id,
                              source_demand_id=demand.id)
    elif verdict == 'nao_urgente':
        demand.priority = 'normal'
        if address:
            rule = TriageRule(kind='rebaixar', match_type='remetente',
                              pattern=address, front_id=demand.front_id,
                              source_demand_id=demand.id)
    elif verdict == 'nao_demanda':
        demand.stage = 'perdido'
        if address:
            rule = TriageRule(kind='suprimir', match_type='remetente',
                              pattern=address, front_id=demand.front_id,
                              source_demand_id=demand.id)
    elif verdict == 'nao_replicar':
        demand.stage = 'perdido'
        if domain:
            rule = TriageRule(
                kind='suprimir', match_type='dominio_assunto',
                pattern=f'{domain}|{subject_pattern(subject)}',
                front_id=demand.front_id, source_demand_id=demand.id)
    if rule:
        existing = db.exec(select(TriageRule).where(
            TriageRule.kind == rule.kind,
            TriageRule.match_type == rule.match_type,
            TriageRule.pattern == rule.pattern,
            TriageRule.active == True)).first()  # noqa: E712
        if existing:
            rule = existing
        else:
            db.add(rule)
            db.flush()
    labels = {'urgente': 'Urgente', 'nao_urgente': 'Não é urgente',
              'nao_demanda': 'Não é demanda',
              'nao_replicar': 'Não replicar assim'}
    db.add(Event(demand_id=demand.id, description=(
        f'Feedback do usuário: {labels[verdict]}.'
        + (f' Regra aprendida: {rule.kind} ({rule.match_type}: {rule.pattern}).'
           if rule else ''))))
    db.add(demand)
    return rule


def feedback_summary(db: Session, limit: int = 12) -> str:
    """Resumo das regras aprendidas para o contexto do Emerson (sem corpos)."""
    rules = db.exec(select(TriageRule).where(TriageRule.active == True)  # noqa: E712
                    .order_by(TriageRule.id.desc()).limit(limit)).all()
    if not rules:
        return ''
    lines = [f'- {r.kind} quando {r.match_type} = {r.pattern}'
             for r in rules]
    return ('Regras aprendidas com o feedback do Marcos nas demandas '
            'automáticas (e-mail e agenda):\n' + '\n'.join(lines))


class FeedbackInput(BaseModel):
    verdict: str


def rule_out(rule: TriageRule) -> dict:
    return {**rule.model_dump(), 'created_at': as_utc(rule.created_at)}


def router(engine, session, vault, demo, connector=mail.connect):
    api = APIRouter()

    @api.post('/triage/run')
    def run_now():
        if demo:
            raise HTTPException(409, 'Triagem real indisponível na demonstração.')
        return {'counts': run_pending(engine, vault, connector)}

    @api.get('/triage/rules')
    def rules(db: Session = Depends(session)):
        return [rule_out(r) for r in db.exec(select(TriageRule).where(
            TriageRule.active == True).order_by(TriageRule.id.desc())).all()]  # noqa: E712

    @api.delete('/triage/rules/{identifier}', status_code=204)
    def remove_rule(identifier: int, db: Session = Depends(session)):
        rule = db.get(TriageRule, identifier)
        if not rule:
            raise HTTPException(404, 'Regra não encontrada.')
        rule.active = False
        db.add(rule)
        db.commit()

    @api.get('/triage/log')
    def log(limit: int = 100, db: Session = Depends(session)):
        rows = db.exec(select(TriageLog).order_by(TriageLog.id.desc())
                       .limit(max(1, min(limit, 300)))).all()
        result = []
        for row in rows:
            message = db.get(Email, row.email_id)
            result.append({
                **row.model_dump(), 'created_at': as_utc(row.created_at),
                'sender': message.sender if message else '',
                'subject': message.subject if message else '',
                'monitor_read': bool(message and message.monitor_read),
            })
        return result

    @api.post('/demands/{identifier}/feedback')
    def feedback(identifier: int, payload: FeedbackInput,
                 db: Session = Depends(session)):
        demand = db.get(Demand, identifier)
        if not demand:
            raise HTTPException(404, 'Demanda não encontrada.')
        try:
            rule = apply_feedback(db, demand, payload.verdict)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        db.commit()
        db.refresh(demand)
        if rule:
            db.refresh(rule)
        return {'demand': demand, 'rule': rule_out(rule) if rule else None}

    @api.post('/emails/{identifier}/undo-read')
    def undo(identifier: int):
        if not undo_read(engine, vault, identifier, connector):
            raise HTTPException(404, 'E-mail não encontrado.')
        return {'ok': True}

    return api
