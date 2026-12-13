"""Central de notificações: um registro persistente, deduplicado por chave.

Tipos (kind): emerson, decisao, feedback, compromisso, email, site,
formulario, sincronizacao, atualizacao, lembrete, resumo, instagram.
Severidades: critica (site fora, erro de sync), importante (decisão,
e-mail de ação, compromisso próximo), info (briefing, resumo, atualização).

Regra anti-spam: cada evento real tem uma chave única (ex.: email:42,
site:down:7, compromisso:event:9:2026-12-13). Gerar de novo nunca duplica,
e dispensar uma notificação não faz ela renascer na próxima rodada.
Só entra o que pede atenção: e-mail importante/de ação já triado, decisão
pendente do Emerson, compromisso começando em até 60 minutos, falha real.
"""
from datetime import timedelta

from sqlmodel import Session, select

from .models import (AgendaEvent, Email, EmailAccount, EmailAnalysis,
                     EmersonBriefing, EmersonEmailReview, EmersonQuestion,
                     EmersonSuggestion, FormEntry, Notice, Setting, Site,
                     SiteIncident, as_utc, now)

SEVERITIES = ('critica', 'importante', 'info')
UPCOMING_MINUTES = 60
RECENT_DAYS = 14


def ensure(db: Session, *, key, kind, title, body='', severity='info',
           front_id=None, source_type='', source_ref='', action_page='',
           demand_id=None, reminder_id=None, desktop='pendente', instant=None):
    """Cria se a chave ainda não existe. Devolve True se criou."""
    if db.exec(select(Notice).where(Notice.key == key)).first():
        return False
    db.add(Notice(key=key, kind=kind, title=title[:300], body=body[:2000],
                  severity=severity if severity in SEVERITIES else 'info',
                  front_id=front_id, source_type=source_type,
                  source_ref=str(source_ref), action_page=action_page,
                  demand_id=demand_id, reminder_id=reminder_id,
                  desktop_status=desktop, created_at=instant or now()))
    return True


def output(item: Notice) -> dict:
    values = item.model_dump()
    values['created_at'] = as_utc(item.created_at)
    values['dismissed_at'] = as_utc(item.dismissed_at)
    return values


def _setting(db, key):
    row = db.get(Setting, key)
    return row.value if row else ''


def generate_local(db: Session, instant=None, demo=False) -> int:
    """Varre o estado local e materializa notificações que ainda faltam.

    Idempotente e sem rede: funciona sem a ponte do Emerson. Quem chama
    decide o commit. Devolve quantas foram criadas.
    """
    instant = as_utc(instant or now())
    desktop = 'silenciada' if demo else 'pendente'
    created = 0

    def add(**kwargs):
        nonlocal created
        created += ensure(db, desktop=desktop, instant=instant, **kwargs)

    # Emerson: briefing mais recente, decisões pendentes, respostas novas.
    briefing = db.exec(select(EmersonBriefing).order_by(
        EmersonBriefing.id.desc())).first()
    if briefing:
        add(key=f'emerson-briefing:{briefing.id}', kind='emerson',
            title='Novo briefing do Emerson', body=briefing.title,
            severity='info', source_type='briefing', source_ref=briefing.id,
            action_page='Emerson')
    for item in db.exec(select(EmersonSuggestion).where(
            EmersonSuggestion.status == 'pendente')).all():
        if item.kind == 'feedback':
            add(key=f'emerson-feedback:{item.id}', kind='feedback',
                title='Como foi?', body=item.title, severity='importante',
                front_id=item.front_id, source_type='suggestion',
                source_ref=item.id, action_page='Emerson')
        else:
            add(key=f'emerson-suggestion:{item.id}', kind='decisao',
                title='Decisão pendente do Emerson', body=item.title,
                severity='importante', front_id=item.front_id,
                source_type='suggestion', source_ref=item.id,
                action_page='Emerson')
    for question in db.exec(select(EmersonQuestion).where(
            EmersonQuestion.status == 'respondida',
            EmersonQuestion.answered_at >= instant - timedelta(days=RECENT_DAYS))).all():
        add(key=f'emerson-answer:{question.id}', kind='emerson',
            title='Emerson respondeu sua pergunta',
            body=(question.answer or '')[:200], severity='importante',
            source_type='question', source_ref=question.id,
            action_page='Emerson')

    # E-mails importantes já triados (recentes, para não inundar ao atualizar).
    accounts = {a.id: a for a in db.exec(select(EmailAccount)).all()}
    analyses = db.exec(select(EmailAnalysis).where(
        EmailAnalysis.importancia.in_(('acao', 'importante')),
        EmailAnalysis.provisional == False)).all()  # noqa: E712
    for analysis in analyses:
        message = db.get(Email, analysis.email_id)
        if not message or message.folder != 'INBOX':
            continue
        when = as_utc(message.date) if message.date else None
        if when and when < instant - timedelta(days=RECENT_DAYS):
            continue
        account = accounts.get(message.account_id)
        add(key=f'email-importante:{message.id}', kind='email',
            title=('E-mail para agir' if analysis.importancia == 'acao'
                   else 'E-mail importante'),
            body=f'{message.subject} — {message.sender}'[:300],
            severity='importante',
            front_id=account.front_id if account else None,
            source_type='email', source_ref=message.id, action_page='E-mails')
    for review in db.exec(select(EmersonEmailReview).where(
            EmersonEmailReview.importance.in_(('acao', 'importante')))).all():
        message = db.get(Email, review.email_id)
        if not message:
            continue
        account = accounts.get(message.account_id)
        add(key=f'emerson-email-review:{review.id}', kind='emerson',
            title='Emerson destacou um e-mail',
            body=f'{message.subject} — {review.explanation}'[:300],
            severity='importante',
            front_id=account.front_id if account else None,
            source_type='email', source_ref=message.id, action_page='E-mails')

    # Sites fora e formulários esperando.
    sites = {s.id: s for s in db.exec(select(Site)).all()}
    for incident in db.exec(select(SiteIncident).where(
            SiteIncident.closed_at == None)).all():  # noqa: E711
        site = sites.get(incident.site_id)
        if site:
            add(key=f'site:down:{incident.id}', kind='site',
                title=f'Falha em {site.name}', body=incident.detail,
                severity='critica', front_id=site.front_id,
                source_type='site', source_ref=site.id, action_page='Sites')
    for entry in db.exec(select(FormEntry).where(
            FormEntry.status == 'pendente')).all():
        add(key=f'form:{entry.id}', kind='formulario',
            title='Novo contato pelo site', body=entry.subject,
            severity='importante', front_id=entry.front_id,
            source_type='form', source_ref=entry.id, action_page='Sites')

    # Erros de sincronização conhecidos pelo backend.
    for account in accounts.values():
        if account.status == 'erro':
            add(key=f'sync-email:{account.id}:{account.status_detail[:80]}',
                kind='sincronizacao',
                title=f'E-mail sem sincronizar: {account.address}',
                body=account.status_detail, severity='critica',
                front_id=account.front_id, source_type='email_account',
                source_ref=account.id, action_page='Configurações')
    for key_name, label in (('google_error', 'Google Agenda'),
                            ('google_read_error', 'Leitura do Google Agenda'),
                            ('emerson:status', 'Ponte do Emerson'),
                            ('relay:status', 'Relay de formulários')):
        value = _setting(db, key_name)
        if value and ('erro' in value.lower() or 'falha' in value.lower()):
            add(key=f'sync:{key_name}:{value[:80]}', kind='sincronizacao',
                title=f'{label} com problema', body=value,
                severity='critica', source_type='sync', source_ref=key_name,
                action_page='Configurações')

    # Compromisso começando em breve (uma vez por compromisso).
    horizon = instant + timedelta(minutes=UPCOMING_MINUTES)
    for event in db.exec(select(AgendaEvent).where(
            AgendaEvent.status == 'pendente',
            AgendaEvent.all_day == False,  # noqa: E712
            AgendaEvent.starts_at >= instant,
            AgendaEvent.starts_at <= horizon)).all():
        add(key=f'compromisso-proximo:event:{event.id}', kind='compromisso',
            title='Compromisso em breve', body=event.title,
            severity='importante', front_id=event.front_id,
            source_type='event', source_ref=event.id,
            action_page='Visão geral')
    return created
