"""Ponte Emerson: briefing/prioridades, cards de ação, perguntas e reanálise de e-mails.

O Emerson (agente na nuvem) publica no relay do VPS com um token próprio;
este cliente usa a mesma URL e o token do aplicativo já configurados para
os formulários (Sites → Formulários).

Fila local que nunca bloqueia: perguntar sempre funciona. Sem URL/token a
pergunta fica 'na_fila_local' (persistida) e a sincronização a envia assim
que a ponte for configurada — nada se perde em restart. Falha do relay
nunca apaga o que já foi sincronizado. A Qwen continua só na triagem local;
ao Emerson vão apenas resumos sinalizados (metadados + resumo), nunca
credenciais nem corpo completo. E-mail nunca é enviado daqui: card de
e-mail aceito só devolve o rascunho (mailto/copiar) para o usuário enviar.
"""
import hashlib
import json
import re
import threading
import unicodedata
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, TypeAdapter, field_validator
from sqlmodel import Session, select

from pathlib import Path

from . import agenda_api, knowledge, triage
from .inbox import setting
from .models import (AgendaEvent, Demand, Email, EmailAccount, EmailAnalysis,
                     EmersonBriefing, EmersonEmailReview, EmersonQuestion,
                     EmersonSuggestion, Event, Notice, Reminder, Setting, as_utc, now)

_lock = threading.Lock()
RESPONSE_LIMIT = 1_000_000
DEFAULT_CADENCE_HOURS = 2
SUGGESTION_KINDS = ('compromisso', 'demanda', 'tarefa', 'email', 'feedback', 'ambos')
ACTION_TYPES = ('add_event', 'update_event', 'create_demand', 'create_task')
# Compromisso importante p/ card de feedback: palavra-chave no título ou >=45min.
FEEDBACK_KEYWORDS = ('consulta', 'reuniao', 'medico', 'dentista', 'entrevista',
                     'apresentacao', 'exame', 'pre-natal', 'prenatal')
FEEDBACK_WINDOW_DAYS = 7


def _front_ok(value):
    return value is None or 1 <= value <= 4 or 101 <= value <= 9999


def context_to_text(value):
    """Contexto pode vir texto ou objeto/lista; guarda texto (JSON se estruturado)."""
    if value is None:
        return ''
    if isinstance(value, str):
        return value[:8000]
    return json.dumps(value, ensure_ascii=False)[:8000]


def context_out(value):
    if not value:
        return ''
    if value[:1] in ('{', '['):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


class PriorityItem(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default='', max_length=1000)
    area: str = Field(default='', max_length=100)
    urgency: str = Field(default='normal', pattern=r'^(alta|normal|baixa)$')


class RelayBriefing(BaseModel):
    id: int = Field(gt=0)
    briefing_id: str = Field(min_length=8, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default='', max_length=4000)
    priorities: list[PriorityItem] = Field(default_factory=list, max_length=20)
    created_at: datetime


class RelayAction(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    type: str = Field(pattern=r'^(add_event|update_event|create_demand|create_task)$')
    label: str = Field(default='', max_length=200)
    title: str | None = Field(default=None, max_length=300)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    front_id: int | None = None
    event_ref: str | None = Field(default=None, max_length=60)
    detail: str | None = Field(default=None, max_length=2000)

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not _front_ok(value):
            raise ValueError('front_id inválido')
        return value


class RelayQuestion(BaseModel):
    id: int = Field(gt=0)
    question_id: str = Field(min_length=8, max_length=120)
    text: str = Field(min_length=1, max_length=4000)
    context: str | dict | list | None = None
    answer: str | None = Field(default=None, max_length=10000)
    actions: list[RelayAction] = Field(default_factory=list, max_length=10)
    created_at: datetime
    answered_at: datetime | None = None


class RelaySuggestion(BaseModel):
    id: int = Field(gt=0)
    suggestion_id: str = Field(min_length=8, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default='', max_length=2000)
    area: str = Field(default='profissional', pattern=r'^(pessoal|profissional|ambos)$')
    kind: str = Field(default='compromisso',
                      pattern=r'^(compromisso|demanda|tarefa|email|feedback|ambos)$')
    front_id: int | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    email_to: str = Field(default='', max_length=300)
    email_subject: str = Field(default='', max_length=300)
    email_body: str = Field(default='', max_length=8000)
    context: str | dict | list | None = None
    created_at: datetime

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not _front_ok(value):
            raise ValueError('front_id inválido')
        return value


class RelayReview(BaseModel):
    summary_id: str
    review: dict | None = None
    reviewed_at: datetime | None = None


class QuestionInput(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    context: str | dict | list | None = None

    @field_validator('text')
    @classmethod
    def strip_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Escreva a pergunta.')
        return value


class ConfigInput(BaseModel):
    cadence_hours: int = Field(ge=1, le=24)


class AcceptInput(BaseModel):
    """Edição opcional ao aceitar um card (o que o usuário ajustou na tela)."""
    title: str | None = Field(default=None, min_length=1, max_length=300)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    front_id: int | None = None

    @field_validator('title')
    @classmethod
    def strip_title(cls, value):
        if value is not None and not value.strip():
            raise ValueError('Informe o título.')
        return value.strip() if value else value

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not _front_ok(value):
            raise ValueError('Frente inválida: use 1-4 (trabalho) ou 101+ (pessoal).')
        return value


class FeedbackInput(BaseModel):
    text: str = Field(min_length=1, max_length=4000)

    @field_validator('text')
    @classmethod
    def strip_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Conte como foi.')
        return value


def configured(db, vault):
    return bool(setting(db, 'relay:url', '')) and bool(vault.get('relay:token'))


def cadence_hours(db):
    try:
        return min(24, max(1, int(setting(db, 'emerson:cadence_hours', str(DEFAULT_CADENCE_HOURS)))))
    except ValueError:
        return DEFAULT_CADENCE_HOURS


def _read_json(client, method, path, payload=None, optional=False):
    try:
        with client.stream(method, path, json=payload) as response:
            if optional and response.status_code == 404:
                return None  # relay antigo, sem este recurso ainda
            response.raise_for_status()
            content = bytearray()
            for chunk in response.iter_bytes():
                content.extend(chunk)
                if len(content) > RESPONSE_LIMIT:
                    raise ValueError('response size')
    except httpx.HTTPStatusError:
        if optional:
            raise
        raise
    return json.loads(bytes(content)) if content else None


def _flagged_summaries(db):
    """Resumos sinalizados pela Qwen (não provisórios), prontos para o Emerson."""
    items = []
    analyses = db.exec(select(EmailAnalysis).where(
        EmailAnalysis.importancia.in_(('acao', 'importante', 'revisar')),
        EmailAnalysis.provisional == False).order_by(EmailAnalysis.email_id.desc()).limit(100)).all()  # noqa: E712
    for analysis in analyses:
        email = db.get(Email, analysis.email_id)
        if not email:
            continue
        account = db.get(EmailAccount, email.account_id)
        fingerprint = hashlib.sha256(
            f'{analysis.importancia}|{analysis.resumo}'.encode()).hexdigest()[:8]
        summary_id = f'email-{email.id:04d}-{fingerprint}'
        record = db.exec(select(EmersonEmailReview).where(
            EmersonEmailReview.email_id == email.id)).first()
        if record and record.summary_id != summary_id:
            record.summary_id = summary_id
            record.sent_at = None
            record.importance = None
            record.explanation = ''
            record.reviewed_at = None
            db.add(record)
        elif not record:
            record = EmersonEmailReview(email_id=email.id, summary_id=summary_id)
            db.add(record)
        if record.sent_at is None:
            items.append({'summary_id': summary_id,
                          'account_label': account.address if account else '',
                          'front_id': account.front_id if account else None,
                          'sender': email.sender[:300], 'subject': email.subject[:300],
                          'received_at': as_utc(email.date).isoformat() if email.date else None,
                          'qwen_importance': analysis.importancia,
                          'qwen_summary': (analysis.resumo or analysis.motivo)[:1000],
                          'suggested_action': (analysis.acao_sugerida or '')[:500] or None})
    db.commit()
    return items


def _normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text or '')
                   if not unicodedata.combining(c)).lower()


def generate_feedback_cards(db, instant=None):
    """Card local 'Como foi: X?' quando um compromisso importante termina.

    Idempotente por evento (source_key único): rodar de novo nunca duplica.
    Só olha os últimos FEEDBACK_WINDOW_DAYS dias para não inundar a tela
    com compromissos antigos ao atualizar o Monitor.
    """
    instant = as_utc(instant or now())
    created = 0
    events = db.exec(select(AgendaEvent).where(
        AgendaEvent.status != 'cancelado',
        AgendaEvent.ends_at <= instant,
        AgendaEvent.ends_at >= instant - timedelta(days=FEEDBACK_WINDOW_DAYS))).all()
    for event in events:
        duration = as_utc(event.ends_at) - as_utc(event.starts_at)
        important = (duration >= timedelta(minutes=45) or
                     any(word in _normalize(event.title) for word in FEEDBACK_KEYWORDS))
        if not important or event.all_day:
            continue
        key = f'local-feedback:event:{event.id}'
        if db.exec(select(EmersonSuggestion).where(
                EmersonSuggestion.source_key == key)).first():
            continue
        zone = agenda_api.agenda_zone(db)
        when = agenda_api.format_when_pt(agenda_api.event_out(event), zone)
        context = (f'Compromisso que acabou de terminar: {event.title}. Quando: {when}.'
                   + (f' Onde: {event.location}.' if event.location else '')
                   + (f' Detalhes: {event.description}' if event.description else '')
                   + f' (ref event:{event.id})')
        record = EmersonSuggestion(
            source_key=key, suggestion_id=f'feedback-event-{event.id}',
            title=f'Como foi: {event.title}?'[:200],
            detail='Conte ao Emerson como foi e ele continua o trabalho a partir daí.',
            area='pessoal' if (event.front_id or 0) >= 101 else 'profissional',
            kind='feedback', front_id=event.front_id,
            starts_at=as_utc(event.starts_at), ends_at=as_utc(event.ends_at),
            context=context)
        db.add(record)
        db.flush()
        db.add(Notice(key=f'emerson-feedback:{record.id}', kind='feedback',
                      title='Como foi?', body=event.title[:200], severity='importante',
                      front_id=event.front_id, source_type='suggestion',
                      source_ref=str(record.id), action_page='Emerson'))
        created += 1
    if created:
        db.commit()
    return created


def _merge_actions(question, remote_actions):
    """Guarda as ações da resposta preservando applied/result já executados."""
    try:
        current = {a.get('id'): a for a in json.loads(question.answer_actions or '[]')}
    except ValueError:
        current = {}
    merged = []
    for action in remote_actions:
        data = action.model_dump(mode='json')
        previous = current.get(data['id'], {})
        data['applied'] = bool(previous.get('applied'))
        data['result'] = previous.get('result')
        merged.append(data)
    question.answer_actions = json.dumps(merged, ensure_ascii=False)


def sync(engine, vault, *, transport=None):
    """Sincroniza tudo com o relay. False = desligado ou relay fora (dados locais preservados).

    Os cards locais de feedback são gerados mesmo sem ponte configurada.
    """
    if not _lock.acquire(blocking=False):
        return False
    try:
        with Session(engine) as db:
            generate_feedback_cards(db)
            url = setting(db, 'relay:url', '')
            enabled = configured(db, vault)
        token = vault.get('relay:token')
        if not enabled or not url or not token:
            return False
        try:
            with httpx.Client(timeout=15, trust_env=False, transport=transport, follow_redirects=False,
                              headers={'Authorization': f'Bearer {token}'}) as client:
                briefing_data = _read_json(client, 'GET', f'{url}/emerson/briefing/latest')
                suggestions_data = _read_json(client, 'GET', f'{url}/emerson/suggestions', optional=True)
                questions_data = _read_json(client, 'GET', f'{url}/emerson/questions')
                with Session(engine) as db:
                    # Base de conhecimento: só perfil/resumos curtos como
                    # contexto da pergunta; arquivo inteiro nunca sai daqui.
                    files = setting(db, 'files_dir', '')
                    kb_context = knowledge.context_for_emerson(
                        db, Path(files) if files else None)
                    learned = triage.feedback_summary(db)
                    from . import demand_files
                    personal = demand_files.personal_metadata_summary(db)
                    if personal:
                        learned = f'{learned}\n\n{personal}' if learned else personal
                    if learned:
                        kb_context = f'{kb_context}\n\n{learned}' if kb_context else learned
                    pending = []
                    for q in db.exec(select(EmersonQuestion).where(
                            EmersonQuestion.status.in_(
                                ('na_fila_local', 'aguardando_envio')))).all():
                        context = context_out(q.context)
                        if kb_context:
                            extra = ('Base de conhecimento dos projetos '
                                     f'(perfil/resumos):\n{kb_context}')
                            context = f'{context}\n\n{extra}' if context else extra
                        pending.append((q.question_id, q.text, context))
                    summaries = _flagged_summaries(db)
                sent = set()
                for question_id, text, context in pending:
                    payload = {'question_id': question_id, 'text': text}
                    if context:
                        payload['context'] = context
                    _read_json(client, 'POST', f'{url}/emerson/questions', payload)
                    sent.add(question_id)
                sent_summaries = set()
                for start in range(0, len(summaries), 20):
                    chunk = summaries[start:start + 20]
                    result = _read_json(client, 'POST', f'{url}/emerson/email-summaries',
                                        {'items': chunk}, optional=True)
                    if result is None:
                        break
                    sent_summaries.update(item['summary_id'] for item in chunk)
                reviews_data = _read_json(client, 'GET', f'{url}/emerson/email-reviews', optional=True)
            briefing = RelayBriefing.model_validate(briefing_data) if briefing_data else None
            remote_questions = TypeAdapter(list[RelayQuestion]).validate_python(questions_data or [])
            remote_suggestions = TypeAdapter(list[RelaySuggestion]).validate_python(suggestions_data or [])
            remote_reviews = TypeAdapter(list[RelayReview]).validate_python(reviews_data or [])
            source = hashlib.sha256(url.encode()).hexdigest()[:24]
            with Session(engine) as db:
                if briefing:
                    key = f'{source}:{briefing.briefing_id}'
                    if not db.exec(select(EmersonBriefing).where(EmersonBriefing.source_key == key)).first():
                        record = EmersonBriefing(
                            source_key=key, briefing_id=briefing.briefing_id, title=briefing.title,
                            summary=briefing.summary,
                            priorities=json.dumps([item.model_dump() for item in briefing.priorities],
                                                  ensure_ascii=False),
                            published_at=as_utc(briefing.created_at))
                        db.add(record)
                        db.flush()
                        db.add(Notice(key=f'emerson-briefing:{record.id}', kind='emerson',
                                      title='Novo briefing do Emerson', body=briefing.title[:200],
                                      source_type='briefing', source_ref=str(record.id),
                                      action_page='Emerson'))
                for item in remote_suggestions:
                    key = f'{source}:{item.suggestion_id}'
                    if not db.exec(select(EmersonSuggestion).where(EmersonSuggestion.source_key == key)).first():
                        record = EmersonSuggestion(
                            source_key=key, suggestion_id=item.suggestion_id, title=item.title,
                            detail=item.detail, area=item.area, kind=item.kind, front_id=item.front_id,
                            starts_at=as_utc(item.starts_at) if item.starts_at else None,
                            ends_at=as_utc(item.ends_at) if item.ends_at else None,
                            email_to=item.email_to, email_subject=item.email_subject,
                            email_body=item.email_body, context=context_to_text(item.context))
                        db.add(record)
                        db.flush()
                        db.add(Notice(key=f'emerson-suggestion:{record.id}', kind='decisao',
                                      title='Decisão pendente do Emerson', body=item.title[:200],
                                      severity='importante', front_id=item.front_id,
                                      source_type='suggestion', source_ref=str(record.id),
                                      action_page='Emerson'))
                remote_by_id = {item.question_id: item for item in remote_questions}
                for question in db.exec(select(EmersonQuestion)).all():
                    remote = remote_by_id.get(question.question_id)
                    if remote and remote.answer:
                        if question.answer != remote.answer:
                            if not db.exec(select(Notice).where(Notice.key == f'emerson-answer:{question.id}')).first():
                                db.add(Notice(key=f'emerson-answer:{question.id}', kind='emerson',
                                              title='Emerson respondeu sua pergunta', body=remote.answer[:200],
                                              severity='importante', source_type='question',
                                              source_ref=str(question.id), action_page='Emerson'))
                        question.answer = remote.answer
                        question.answered_at = as_utc(remote.answered_at) if remote.answered_at else now()
                        question.status = 'respondida'
                        _merge_actions(question, remote.actions)
                    elif question.status in ('na_fila_local', 'aguardando_envio') and \
                            (remote or question.question_id in sent):
                        question.status = 'aguardando_resposta'
                    db.add(question)
                for record in db.exec(select(EmersonEmailReview)).all():
                    if record.summary_id in sent_summaries and record.sent_at is None:
                        record.sent_at = now()
                    db.add(record)
                reviews_by_id = {item.summary_id: item for item in remote_reviews if item.review}
                for record in db.exec(select(EmersonEmailReview)).all():
                    remote = reviews_by_id.get(record.summary_id)
                    if remote:
                        record.importance = remote.review.get('importance')
                        record.explanation = str(remote.review.get('explanation', ''))[:2000]
                        record.area = str(remote.review.get('area', ''))
                        record.reviewed_at = as_utc(remote.reviewed_at) if remote.reviewed_at else now()
                        db.add(record)
                db.merge(Setting(key='emerson:status', value='Conectado'))
                db.merge(Setting(key='emerson:last_sync', value=now().isoformat()))
                db.commit()
            return True
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            with Session(engine) as db:
                db.merge(Setting(key='emerson:status',
                                 value='Falha ao sincronizar com o relay. O último briefing foi mantido.'))
                db.commit()
            return False
    finally:
        _lock.release()


def briefing_out(record):
    if not record:
        return None
    return {'id': record.id, 'briefing_id': record.briefing_id, 'title': record.title,
            'summary': record.summary, 'priorities': json.loads(record.priorities or '[]'),
            'published_at': as_utc(record.published_at), 'synced_at': as_utc(record.synced_at)}


def question_out(question):
    try:
        actions = json.loads(question.answer_actions or '[]')
    except ValueError:
        actions = []
    return {'id': question.id, 'question_id': question.question_id, 'text': question.text,
            'context': context_out(question.context),
            'answer': question.answer, 'answer_actions': actions, 'status': question.status,
            'created_at': as_utc(question.created_at), 'answered_at': as_utc(question.answered_at)}


def email_draft(item):
    to = item.email_to or ''
    subject = item.email_subject or item.title
    body = item.email_body or item.detail or ''
    mailto = f'mailto:{quote(to)}?subject={quote(subject)}&body={quote(body)}'
    return {'to': to, 'subject': subject, 'body': body, 'mailto': mailto}


def suggestion_out(item):
    try:
        result = json.loads(item.result) if item.result else None
    except ValueError:
        result = item.result
    return {'id': item.id, 'suggestion_id': item.suggestion_id, 'title': item.title,
            'detail': item.detail, 'area': item.area, 'kind': item.kind, 'front_id': item.front_id,
            'starts_at': as_utc(item.starts_at), 'ends_at': as_utc(item.ends_at),
            'email_to': item.email_to, 'email_subject': item.email_subject,
            'email_body': item.email_body, 'context': item.context,
            'status': item.status, 'result': result,
            'draft': email_draft(item) if item.kind == 'email' else None,
            'reminder_id': item.reminder_id, 'demand_id': item.demand_id,
            'event_id': item.event_id, 'created_at': as_utc(item.created_at)}


def review_out(db, record):
    email = db.get(Email, record.email_id)
    analysis = db.get(EmailAnalysis, record.email_id)
    return {'id': record.id, 'email_id': record.email_id,
            'subject': email.subject if email else '', 'sender': email.sender if email else '',
            'qwen_importance': analysis.importancia if analysis else None,
            'importance': record.importance, 'explanation': record.explanation,
            'area': record.area, 'reviewed_at': as_utc(record.reviewed_at)}


def _create_demand(db, title, front_id, starts_at, detail, origin_ref=''):
    demand = Demand(title=title[:300], front_id=front_id if front_id and 1 <= front_id <= 4 else 1,
                    channel='manual',
                    due=as_utc(starts_at).date() if starts_at else None,
                    summary=(detail or '')[:6000], origin_ref=origin_ref,
                    created_by='emerson')
    db.add(demand)
    db.flush()
    db.add(Event(demand_id=demand.id, description='Demanda criada a partir do Emerson.'))
    return demand


def _create_event(db, title, starts_at, ends_at, front_id, description, origin_key):
    existing = db.exec(select(AgendaEvent).where(
        AgendaEvent.origin_key == origin_key)).first() if origin_key else None
    if existing:
        return existing
    start = as_utc(starts_at)
    end = as_utc(ends_at) if ends_at else start + timedelta(hours=1)
    if end <= start:
        end = start + timedelta(hours=1)
    event = AgendaEvent(title=title[:300], starts_at=start, ends_at=end, front_id=front_id,
                        description=(description or '')[:4000], origin_key=origin_key)
    db.add(event)
    db.flush()
    return event


def _create_reminder(db, text, when, demand_id, origin_key):
    existing = db.exec(select(Reminder).where(
        Reminder.origin_key == origin_key)).first() if origin_key else None
    if existing:
        return existing
    reminder = Reminder(text=text[:300], when=as_utc(when), demand_id=demand_id,
                        origin_key=origin_key)
    db.add(reminder)
    db.flush()
    return reminder


def accept_suggestion(db, item, edits=None):
    """Executa o card conforme o kind. Idempotente: aceitar de novo não duplica."""
    if item.status != 'pendente':
        return item
    if edits:
        for key, value in edits.model_dump(exclude_unset=True).items():
            if value is not None:
                setattr(item, key, as_utc(value) if key in ('starts_at', 'ends_at') else value)
    origin = f'emerson-suggestion:{item.id}'
    result = {'kind': item.kind, 'id': None, 'ref': None, 'label': item.title}
    demand = None
    if item.kind in ('demanda', 'ambos'):
        demand = _create_demand(db, item.title, item.front_id, item.starts_at, item.detail)
        item.demand_id = demand.id
        result.update(id=demand.id, ref=f'demand:{demand.id}')
    if item.kind in ('compromisso', 'ambos'):
        if item.starts_at:
            event = _create_event(db, item.title, item.starts_at, item.ends_at,
                                  item.front_id, item.detail, origin)
            item.event_id = event.id
            # Lembrete de aviso no mesmo horário (escondido na agenda unificada
            # pelo origin_key igual ao do evento; ele só notifica).
            reminder = _create_reminder(db, item.title, item.starts_at,
                                        demand.id if demand else None, origin)
            item.reminder_id = reminder.id
            result.update(id=event.id, ref=f'event:{event.id}',
                          event_id=event.id, reminder_id=reminder.id,
                          demand_id=item.demand_id)
        else:  # compromisso sem hora: vira tarefa para amanhã, nada se perde
            reminder = _create_reminder(db, item.title, now() + timedelta(days=1),
                                        demand.id if demand else None, origin)
            item.reminder_id = reminder.id
            result.update(id=reminder.id, ref=f'reminder:{reminder.id}',
                          reminder_id=reminder.id, demand_id=item.demand_id)
    elif item.kind == 'tarefa':
        reminder = _create_reminder(db, item.title, item.starts_at or now() + timedelta(days=1),
                                    None, origin)
        item.reminder_id = reminder.id
        result.update(id=reminder.id, ref=f'reminder:{reminder.id}', reminder_id=reminder.id)
    elif item.kind == 'email':
        # Nunca envia: só devolve o rascunho para o usuário abrir/copiar.
        result.update(label=item.email_subject or item.title, draft=email_draft(item))
    elif item.kind == 'feedback':
        result.update(label=item.title)
    item.result = json.dumps(result, ensure_ascii=False)
    item.status = 'aceita'
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def apply_action(db, question, action):
    """Executa uma ação estruturada da resposta, localmente e uma vez só."""
    if action.get('applied'):
        return action
    origin = f"emerson-action:{question.question_id}:{action['id']}"
    title = (action.get('title') or action.get('label') or 'Ação do Emerson')[:300]
    starts_at = action.get('starts_at')
    starts_at = as_utc(datetime.fromisoformat(starts_at.replace('Z', '+00:00'))) \
        if isinstance(starts_at, str) else None
    ends_at = action.get('ends_at')
    ends_at = as_utc(datetime.fromisoformat(ends_at.replace('Z', '+00:00'))) \
        if isinstance(ends_at, str) else None
    kind = action['type']
    if kind == 'add_event':
        if not starts_at:
            raise HTTPException(422, 'Esta ação não traz data/hora do compromisso.')
        event = _create_event(db, title, starts_at, ends_at, action.get('front_id'),
                              action.get('detail') or '', origin)
        result = {'kind': kind, 'id': event.id, 'ref': f'event:{event.id}', 'label': title}
    elif kind == 'update_event':
        ref = action.get('event_ref')
        if not ref:
            raise HTTPException(422, 'Esta ação não diz qual compromisso alterar.')
        source, item, _ = agenda_api.get_entry(db, ref)
        zone = agenda_api.agenda_zone(db)
        if source == 'event':
            if action.get('title'):
                item.title = title
            if starts_at:
                item.starts_at = starts_at
            if ends_at:
                item.ends_at = ends_at
            if as_utc(item.ends_at) <= as_utc(item.starts_at):
                item.ends_at = as_utc(item.starts_at) + timedelta(hours=1)
            if action.get('front_id') is not None:
                item.front_id = action['front_id']
            if action.get('detail'):
                item.description = action['detail'][:4000]
        elif source == 'reminder':
            if action.get('title'):
                item.text = title
            if starts_at:
                item.when = starts_at
            item.status = 'pendente'
            item.revision += 1
        else:
            if action.get('title'):
                item.title = title
            if starts_at:
                item.due = starts_at.astimezone(zone).date()
            if action.get('front_id') and 1 <= action['front_id'] <= 4:
                item.front_id = action['front_id']
        db.add(item)
        db.flush()
        result = {'kind': kind, 'id': item.id, 'ref': ref, 'label': title}
    elif kind == 'create_demand':
        existing = db.exec(select(Demand).where(Demand.origin_ref == origin)).first()
        demand = existing or _create_demand(db, title, action.get('front_id'), starts_at,
                                            action.get('detail') or '', origin_ref=origin)
        result = {'kind': kind, 'id': demand.id, 'ref': f'demand:{demand.id}', 'label': title}
    elif kind == 'create_task':
        reminder = _create_reminder(db, title, starts_at or now() + timedelta(days=1),
                                    None, origin)
        result = {'kind': kind, 'id': reminder.id, 'ref': f'reminder:{reminder.id}',
                  'label': title}
    else:  # pragma: no cover - validado na entrada
        raise HTTPException(422, 'Tipo de ação desconhecido.')
    action['applied'] = True
    action['result'] = result
    return action


def router(engine, session, vault, demo):
    routes = APIRouter()

    def writable():
        if demo:
            raise HTTPException(409, 'Saia da demonstração para falar com o Emerson.')

    @routes.get('/emerson')
    def panel(db: Session = Depends(session)):
        generate_feedback_cards(db)  # idempotente; o scheduler também gera a cada minuto
        briefing = db.exec(select(EmersonBriefing).order_by(EmersonBriefing.id.desc())).first()
        questions = db.exec(select(EmersonQuestion).order_by(EmersonQuestion.id.desc()).limit(50)).all()
        suggestions = db.exec(select(EmersonSuggestion).order_by(
            (EmersonSuggestion.status == 'pendente').desc(), EmersonSuggestion.id.desc()).limit(50)).all()
        reviews = db.exec(select(EmersonEmailReview).where(
            EmersonEmailReview.importance != None).order_by(  # noqa: E711
            EmersonEmailReview.id.desc()).limit(50)).all()
        cadence = cadence_hours(db)
        next_expected = None
        if briefing:
            next_expected = as_utc(briefing.published_at) + timedelta(hours=cadence)
        return {'configured': configured(db, vault),
                'status': setting(db, 'emerson:status', 'Não configurado'),
                'last_sync': setting(db, 'emerson:last_sync', ''),
                'cadence_hours': cadence,
                'next_expected_at': next_expected,
                'queued_questions': sum(1 for q in questions
                                        if q.status in ('na_fila_local', 'aguardando_envio')),
                'briefing': briefing_out(briefing),
                'questions': [question_out(question) for question in questions],
                'suggestions': [suggestion_out(item) for item in suggestions],
                'email_reviews': [review_out(db, record) for record in reviews]}

    @routes.put('/emerson/config')
    def save_config(payload: ConfigInput, db: Session = Depends(session)):
        writable()
        db.merge(Setting(key='emerson:cadence_hours', value=str(payload.cadence_hours)))
        db.commit()
        return {'cadence_hours': payload.cadence_hours}

    @routes.post('/emerson/sync')
    def collect():
        writable()
        if not sync(engine, vault):
            raise HTTPException(409, 'Sincronização indisponível. Confira a conexão com o relay em Sites → Formulários. Suas perguntas continuam guardadas na fila local.')
        return {'ok': True}

    @routes.post('/emerson/questions', status_code=201)
    def ask(payload: QuestionInput, db: Session = Depends(session)):
        writable()
        # Nunca bloqueia: sem ponte, guarda na fila local e envia quando ligar.
        status = 'aguardando_envio' if configured(db, vault) else 'na_fila_local'
        question = EmersonQuestion(question_id=uuid.uuid4().hex, text=payload.text,
                                   context=context_to_text(payload.context), status=status)
        db.add(question)
        db.commit()
        db.refresh(question)
        if status == 'aguardando_envio':
            sync(engine, vault)  # tenta enviar já; se o relay estiver fora, fica na fila
            db.refresh(question)
        return question_out(question)

    @routes.post('/emerson/questions/{question_id}/actions/{action_id}/apply')
    def apply(question_id: str, action_id: str, db: Session = Depends(session)):
        writable()
        question = db.exec(select(EmersonQuestion).where(
            EmersonQuestion.question_id == question_id)).first()
        if not question and question_id.isdigit():  # aceita também o id local
            question = db.get(EmersonQuestion, int(question_id))
        if not question:
            raise HTTPException(404, 'Pergunta não encontrada.')
        try:
            actions = json.loads(question.answer_actions or '[]')
        except ValueError:
            actions = []
        action = next((a for a in actions if str(a.get('id')) == action_id), None)
        if action is None:
            raise HTTPException(404, 'Ação não encontrada nesta resposta.')
        action = apply_action(db, question, action)
        question.answer_actions = json.dumps(actions, ensure_ascii=False)
        db.add(question)
        db.commit()
        return {'applied': True, 'result': action.get('result'), 'action': action,
                'question': question_out(question)}

    @routes.post('/emerson/suggestions/{identifier}/accept')
    def accept(identifier: int, payload: AcceptInput | None = None,
               db: Session = Depends(session)):
        writable()
        item = db.get(EmersonSuggestion, identifier)
        if not item:
            raise HTTPException(404, 'Sugestão não encontrada.')
        return suggestion_out(accept_suggestion(db, item, payload))

    @routes.post('/emerson/suggestions/{identifier}/feedback', status_code=201)
    def feedback(identifier: int, payload: FeedbackInput, db: Session = Depends(session)):
        writable()
        item = db.get(EmersonSuggestion, identifier)
        if not item:
            raise HTTPException(404, 'Sugestão não encontrada.')
        if item.kind != 'feedback':
            raise HTTPException(422, 'Este card não é de feedback.')
        if item.status == 'recusada':
            raise HTTPException(409, 'Este card já foi recusado.')
        if item.status == 'aceita':  # idempotente: devolve a pergunta já criada
            try:
                previous_id = json.loads(item.result or '{}').get('question_id')
            except ValueError:
                previous_id = None
            previous = db.exec(select(EmersonQuestion).where(
                EmersonQuestion.question_id == previous_id)).first() if previous_id else None
            if previous:
                return {'suggestion': suggestion_out(item), 'question': question_out(previous)}
        context = context_out(item.context) or item.title
        status = 'aguardando_envio' if configured(db, vault) else 'na_fila_local'
        question = EmersonQuestion(
            question_id=uuid.uuid4().hex,
            text=f'{item.title} {payload.text}'[:4000],
            context=context_to_text(context), status=status)
        db.add(question)
        item.status = 'aceita'
        item.result = json.dumps({'kind': 'feedback', 'id': None, 'ref': None,
                                  'label': item.title, 'question_id': question.question_id},
                                 ensure_ascii=False)
        db.add(item)
        db.commit()
        db.refresh(question)
        db.refresh(item)
        if status == 'aguardando_envio':
            sync(engine, vault)
            db.refresh(question)
        return {'suggestion': suggestion_out(item), 'question': question_out(question)}

    @routes.post('/emerson/suggestions/{identifier}/dismiss')
    def dismiss(identifier: int, db: Session = Depends(session)):
        writable()
        item = db.get(EmersonSuggestion, identifier)
        if not item:
            raise HTTPException(404, 'Sugestão não encontrada.')
        if item.status == 'pendente':
            item.status = 'recusada'
            db.add(item)
            db.commit()
            db.refresh(item)
        return suggestion_out(item)

    return routes
