"""Ponte Emerson: briefing/prioridades, sugestões, perguntas e reanálise de e-mails via relay.

O Emerson (agente na nuvem) publica no relay do VPS com um token próprio;
este cliente usa a mesma URL e o token do aplicativo já configurados para
os formulários (Sites → Formulários). Sem URL/token, fica desligado e nada
é chamado. Falha do relay nunca apaga o que já foi sincronizado.
A Qwen continua só na triagem local; ao Emerson vão apenas resumos
sinalizados (metadados + resumo), nunca credenciais nem corpo completo.
"""
import hashlib
import json
import threading
import uuid
from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, TypeAdapter, field_validator
from sqlmodel import Session, select

from .inbox import setting
from .models import (Demand, Email, EmailAccount, EmailAnalysis, EmersonBriefing,
                     EmersonEmailReview, EmersonQuestion, EmersonSuggestion, Event,
                     Notice, Reminder, Setting, as_utc, now)

_lock = threading.Lock()
RESPONSE_LIMIT = 1_000_000
DEFAULT_CADENCE_HOURS = 2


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


class RelayQuestion(BaseModel):
    id: int = Field(gt=0)
    question_id: str = Field(min_length=8, max_length=120)
    text: str = Field(min_length=1, max_length=4000)
    answer: str | None = Field(default=None, max_length=10000)
    created_at: datetime
    answered_at: datetime | None = None


class RelaySuggestion(BaseModel):
    id: int = Field(gt=0)
    suggestion_id: str = Field(min_length=8, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default='', max_length=2000)
    area: str = Field(default='profissional', pattern=r'^(pessoal|profissional|ambos)$')
    kind: str = Field(default='compromisso', pattern=r'^(compromisso|demanda|ambos)$')
    front_id: int | None = Field(default=None, ge=1, le=4)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    created_at: datetime


class RelayReview(BaseModel):
    summary_id: str
    review: dict | None = None
    reviewed_at: datetime | None = None


class QuestionInput(BaseModel):
    text: str = Field(min_length=1, max_length=4000)

    @field_validator('text')
    @classmethod
    def strip_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Escreva a pergunta.')
        return value


class ConfigInput(BaseModel):
    cadence_hours: int = Field(ge=1, le=24)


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


def sync(engine, vault, *, transport=None):
    """Sincroniza tudo com o relay. False = desligado ou relay fora (dados locais preservados)."""
    if not _lock.acquire(blocking=False):
        return False
    try:
        with Session(engine) as db:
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
                    pending = [(q.question_id, q.text) for q in db.exec(select(EmersonQuestion).where(
                        EmersonQuestion.status == 'aguardando_envio')).all()]
                    summaries = _flagged_summaries(db)
                sent = set()
                for question_id, text in pending:
                    _read_json(client, 'POST', f'{url}/emerson/questions',
                               {'question_id': question_id, 'text': text})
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
                                      title='Novo briefing do Emerson', body=briefing.title[:200]))
                for item in remote_suggestions:
                    key = f'{source}:{item.suggestion_id}'
                    if not db.exec(select(EmersonSuggestion).where(EmersonSuggestion.source_key == key)).first():
                        record = EmersonSuggestion(
                            source_key=key, suggestion_id=item.suggestion_id, title=item.title,
                            detail=item.detail, area=item.area, kind=item.kind, front_id=item.front_id,
                            starts_at=as_utc(item.starts_at) if item.starts_at else None,
                            ends_at=as_utc(item.ends_at) if item.ends_at else None)
                        db.add(record)
                        db.flush()
                        db.add(Notice(key=f'emerson-suggestion:{record.id}', kind='emerson',
                                      title='Sugestão do Emerson', body=item.title[:200]))
                remote_by_id = {item.question_id: item for item in remote_questions}
                for question in db.exec(select(EmersonQuestion)).all():
                    remote = remote_by_id.get(question.question_id)
                    if remote and remote.answer:
                        if question.answer != remote.answer:
                            db.add(Notice(key=f'emerson-answer:{question.id}', kind='emerson',
                                          title='Emerson respondeu sua pergunta', body=remote.answer[:200]))
                        question.answer = remote.answer
                        question.answered_at = as_utc(remote.answered_at) if remote.answered_at else now()
                        question.status = 'respondida'
                    elif question.status == 'aguardando_envio' and (remote or question.question_id in sent):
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
    return {'id': question.id, 'question_id': question.question_id, 'text': question.text,
            'answer': question.answer, 'status': question.status,
            'created_at': as_utc(question.created_at), 'answered_at': as_utc(question.answered_at)}


def suggestion_out(item):
    return {'id': item.id, 'suggestion_id': item.suggestion_id, 'title': item.title,
            'detail': item.detail, 'area': item.area, 'kind': item.kind, 'front_id': item.front_id,
            'starts_at': as_utc(item.starts_at), 'ends_at': as_utc(item.ends_at),
            'status': item.status, 'reminder_id': item.reminder_id, 'demand_id': item.demand_id,
            'created_at': as_utc(item.created_at)}


def review_out(db, record):
    email = db.get(Email, record.email_id)
    analysis = db.get(EmailAnalysis, record.email_id)
    return {'id': record.id, 'email_id': record.email_id,
            'subject': email.subject if email else '', 'sender': email.sender if email else '',
            'qwen_importance': analysis.importancia if analysis else None,
            'importance': record.importance, 'explanation': record.explanation,
            'area': record.area, 'reviewed_at': as_utc(record.reviewed_at)}


def router(engine, session, vault, demo):
    routes = APIRouter()

    def writable():
        if demo:
            raise HTTPException(409, 'Saia da demonstração para falar com o Emerson.')

    @routes.get('/emerson')
    def panel(db: Session = Depends(session)):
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
            raise HTTPException(409, 'Sincronização indisponível. Confira a conexão com o relay em Sites → Formulários.')
        return {'ok': True}

    @routes.post('/emerson/questions', status_code=201)
    def ask(payload: QuestionInput, db: Session = Depends(session)):
        writable()
        if not configured(db, vault):
            raise HTTPException(409, 'Conecte primeiro o relay em Sites → Formulários.')
        question = EmersonQuestion(question_id=uuid.uuid4().hex, text=payload.text)
        db.add(question)
        db.commit()
        db.refresh(question)
        sync(engine, vault)  # tenta enviar já; se o relay estiver fora, fica na fila local
        db.refresh(question)
        return question_out(question)

    @routes.post('/emerson/suggestions/{identifier}/accept')
    def accept(identifier: int, db: Session = Depends(session)):
        writable()
        item = db.get(EmersonSuggestion, identifier)
        if not item:
            raise HTTPException(404, 'Sugestão não encontrada.')
        if item.status != 'pendente':
            return suggestion_out(item)
        demand = None
        if item.kind in ('demanda', 'ambos') and item.front_id:
            demand = Demand(title=item.title, front_id=item.front_id, channel='manual',
                            due=as_utc(item.starts_at).date() if item.starts_at else None,
                            summary=item.detail[:6000], created_by='emerson')
            db.add(demand)
            db.flush()
            db.add(Event(demand_id=demand.id, description='Demanda criada ao aceitar sugestão do Emerson.'))
            item.demand_id = demand.id
        if item.kind in ('compromisso', 'ambos') and item.starts_at:
            reminder = Reminder(text=item.title, when=as_utc(item.starts_at),
                                demand_id=demand.id if demand else None,
                                origin_key=f'emerson-suggestion:{item.id}')
            db.add(reminder)
            db.flush()
            item.reminder_id = reminder.id
        item.status = 'aceita'
        db.add(item)
        db.commit()
        db.refresh(item)
        return suggestion_out(item)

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
