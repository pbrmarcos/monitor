"""Central de notificações: só o acionável, deduplicado por chave.

Poda forte (feedback do Marcos): a maioria dos avisos não prestava para
nada. Entra apenas: falha crítica (site fora, erro de sincronização),
compromisso começando em até 60 minutos, decisão/feedback pendente do
Emerson e resposta nova do Emerson. Briefing, resumo, e-mail importante
(vira demanda na triagem), formulário (vira demanda) e atualização NÃO
geram notificação — ficam nas telas próprias/log silencioso. Meta: sino
perto de zero em dia normal.

Regra anti-spam: cada evento real tem uma chave única. Gerar de novo
nunca duplica, e dispensar não faz renascer na próxima rodada.
"""
import json
from datetime import timedelta

from sqlmodel import Session, select

from .models import (AgendaEvent, Demand, EmailAccount, EmersonQuestion,
                     EmersonSuggestion, Notice, Setting, Site,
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
    # Poda das antigas: avisos informativos/e-mail/formulário não lidos
    # somem da central (continuam no banco como histórico dispensado).
    for old in db.exec(select(Notice).where(
            Notice.read == False,  # noqa: E712
            Notice.dismissed_at == None)).all():  # noqa: E711
        if (old.severity == 'info'
                or old.kind in ('email', 'formulario', 'resumo',
                                'atualizacao', 'instagram')
                or old.key.startswith('emerson-briefing:')
                or old.key.startswith('emerson-email-review:')):
            old.dismissed_at = instant
            old.read = True
            db.add(old)

    def add(**kwargs):
        nonlocal created
        created += ensure(db, desktop=desktop, instant=instant, **kwargs)

    # Emerson: decisões pendentes e respostas novas (briefing não avisa).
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

    # E-mail importante não avisa: a triagem já gera a demanda (ou a
    # decisão). Formulário idem. O sino é só para o acionável.

    # Sites fora.
    sites = {s.id: s for s in db.exec(select(Site)).all()}
    for incident in db.exec(select(SiteIncident).where(
            SiteIncident.closed_at == None)).all():  # noqa: E711
        site = sites.get(incident.site_id)
        if site:
            add(key=f'site:down:{incident.id}', kind='site',
                title=f'Falha em {site.name}', body=incident.detail,
                severity='critica', front_id=site.front_id,
                source_type='site', source_ref=site.id, action_page='Sites')
    # Erros de sincronização conhecidos pelo backend.
    accounts = {a.id: a for a in db.exec(select(EmailAccount)).all()}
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
    # Retornos aguardados vencendo (orçamento enviado sem resposta).
    for demand in db.exec(select(Demand).where(
            Demand.stage == 'aguardando_retorno')).all():
        when = demand.return_date or demand.due
        if when and when <= instant.date() + timedelta(days=1):
            add(key=f'retorno:{demand.id}:{when.isoformat()}',
                kind='retorno', title='Retorno aguardado vencendo',
                body=f'{demand.title} — retorno até {when.strftime("%d/%m/%Y")}',
                severity='importante', front_id=demand.front_id,
                source_type='demand', source_ref=demand.id,
                action_page='Demandas', demand_id=demand.id)
    db.flush()
    for notice in db.exec(select(Notice).where(
            Notice.dismissed_at == None)).all():  # noqa: E711
        status = whatsapp_status_for(db, notice, instant)
        if notice.whatsapp_status != status and notice.whatsapp_status != 'enviada':
            notice.whatsapp_status = status
            db.add(notice)
    return created


# ---- Canal WhatsApp (conversa do Marcos com o Emerson) -----------------
# Mesmo critério seco da central: só importante/crítica, por tipo ligado,
# fora do horário de silêncio. Sem ponte/WhatsApp conectado, fica
# registrado como aguardando_ponte — nenhum envio acontece aqui.
WHATSAPP_TYPES = {
    'retornos': ('retorno',),
    'servicos_sites': ('site', 'sincronizacao'),
    'redes_sociais': ('instagram',),
    'compromissos': ('compromisso', 'lembrete'),
    'decisoes': ('decisao', 'feedback', 'emerson'),
}
WHATSAPP_DEFAULT = {
    'enabled': False,
    'types': {key: True for key in WHATSAPP_TYPES},
    'quiet_start': '22:00', 'quiet_end': '07:00',
}


def whatsapp_config(db: Session) -> dict:
    try:
        saved = json.loads(_setting(db, 'whatsapp_notify') or '{}')
    except ValueError:
        saved = {}
    config = {**WHATSAPP_DEFAULT, **saved}
    config['types'] = {**WHATSAPP_DEFAULT['types'],
                       **(saved.get('types') or {})}
    return config


def save_whatsapp_config(db: Session, payload: dict) -> dict:
    config = whatsapp_config(db)
    if 'enabled' in payload:
        config['enabled'] = bool(payload['enabled'])
    for key in WHATSAPP_TYPES:
        if key in (payload.get('types') or {}):
            config['types'][key] = bool(payload['types'][key])
    for key in ('quiet_start', 'quiet_end'):
        value = str(payload.get(key) or '')
        if len(value) == 5 and value[2] == ':':
            config[key] = value
    db.merge(Setting(key='whatsapp_notify',
                     value=json.dumps(config, ensure_ascii=False)))
    return config


def _in_quiet(config: dict, instant) -> bool:
    current = instant.strftime('%H:%M')
    start, end = config['quiet_start'], config['quiet_end']
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def whatsapp_status_for(db: Session, notice: Notice, instant=None) -> str:
    config = whatsapp_config(db)
    if not config['enabled'] or notice.severity == 'info':
        return 'desligado'
    kind_group = next((group for group, kinds in WHATSAPP_TYPES.items()
                       if notice.kind in kinds), None)
    if not kind_group or not config['types'].get(kind_group):
        return 'desligado'
    if _in_quiet(config, as_utc(instant or now())):
        return 'silencio'
    # Envio real depende da ponte/WhatsApp conectado (fora desta versão).
    return 'aguardando_ponte'
