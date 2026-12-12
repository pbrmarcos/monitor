"""Fila durável de formulários e ponte Emerson. Tokens ficam SOMENTE nos servidores."""
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator


class Submission(BaseModel):
    submission_id: str = Field(min_length=8, max_length=120, pattern=r'^[a-zA-Z0-9_-]+$')
    name: str = Field(default='', max_length=200)
    email: str = Field(min_length=3, max_length=200, pattern=r'^[^@\s]+@[^@\s]+$')
    subject: str = Field(default='Contato pelo site', min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)


class Acknowledgement(BaseModel):
    ids: list[int] = Field(max_length=100)


class PriorityItem(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default='', max_length=1000)
    area: str = Field(default='', max_length=100)
    urgency: str = Field(default='normal', pattern=r'^(alta|normal|baixa)$')


class Briefing(BaseModel):
    """Briefing/prioridades publicados pelo Emerson (agente na nuvem)."""

    briefing_id: str = Field(min_length=8, max_length=120, pattern=r'^[a-zA-Z0-9_-]+$')
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default='', max_length=4000)
    priorities: list[PriorityItem] = Field(default_factory=list, max_length=20)


def _front_ok(value):
    return value is None or 1 <= value <= 4 or 101 <= value <= 9999


def _context_text(value):
    if value is None:
        return ''
    return value[:8000] if isinstance(value, str) else json.dumps(value, ensure_ascii=False)[:8000]


def _context_out(value):
    if not value:
        return ''
    if value[:1] in ('{', '['):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


class QuestionInput(BaseModel):
    question_id: str = Field(min_length=8, max_length=120, pattern=r'^[a-zA-Z0-9_-]+$')
    text: str = Field(min_length=1, max_length=4000)
    context: str | dict | list | None = None

    @field_validator('text')
    @classmethod
    def strip_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Pergunta vazia.')
        return value


class SuggestionInput(BaseModel):
    """Card de sugestão do Emerson; aceitar/recusar acontece no Monitor."""

    suggestion_id: str = Field(min_length=8, max_length=120, pattern=r'^[a-zA-Z0-9_-]+$')
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(default='', max_length=2000)
    area: str = Field(default='profissional', pattern=r'^(pessoal|profissional|ambos)$')
    kind: str = Field(default='compromisso',
                      pattern=r'^(compromisso|demanda|tarefa|email|feedback|ambos)$')
    front_id: int | None = None  # 1-4 trabalho, >=101 pessoal
    starts_at: str | None = Field(default=None, max_length=40)
    ends_at: str | None = Field(default=None, max_length=40)
    email_to: str = Field(default='', max_length=300)
    email_subject: str = Field(default='', max_length=300)
    email_body: str = Field(default='', max_length=8000)
    context: str | dict | list | None = None

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not _front_ok(value):
            raise ValueError('front_id inválido')
        return value


class EmailSummary(BaseModel):
    """Resumo sinalizado pela triagem local (Qwen). Nunca corpo completo nem credenciais."""

    summary_id: str = Field(min_length=8, max_length=120, pattern=r'^[a-zA-Z0-9_-]+$')
    account_label: str = Field(default='', max_length=200)
    front_id: int | None = Field(default=None, ge=1, le=4)
    sender: str = Field(default='', max_length=300)
    subject: str = Field(default='', max_length=300)
    received_at: str | None = Field(default=None, max_length=40)
    qwen_importance: str = Field(default='revisar', pattern=r'^(acao|importante|revisar|info)$')
    qwen_summary: str = Field(default='', max_length=1000)
    suggested_action: str | None = Field(default=None, max_length=500)


class EmailSummaryBatch(BaseModel):
    items: list[EmailSummary] = Field(max_length=20)  # cabe no limite de corpo de 64 KB


class EmailReviewInput(BaseModel):
    importance: str = Field(pattern=r'^(acao|importante|revisar|info)$')
    explanation: str = Field(min_length=1, max_length=2000)
    area: str = Field(default='profissional', pattern=r'^(pessoal|profissional|ambos)$')


class AnswerAction(BaseModel):
    id: str = Field(min_length=1, max_length=120, pattern=r'^[a-zA-Z0-9_-]+$')
    type: str = Field(pattern=r'^(add_event|update_event|create_demand|create_task)$')
    label: str = Field(default='', max_length=200)
    title: str | None = Field(default=None, max_length=300)
    starts_at: str | None = Field(default=None, max_length=40)
    ends_at: str | None = Field(default=None, max_length=40)
    front_id: int | None = None
    event_ref: str | None = Field(default=None, max_length=60)
    detail: str | None = Field(default=None, max_length=2000)

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not _front_ok(value):
            raise ValueError('front_id inválido')
        return value


class AnswerInput(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    actions: list[AnswerAction] = Field(default_factory=list, max_length=10)

    @field_validator('text')
    @classmethod
    def strip_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Resposta vazia.')
        return value


def create_app(database=None, app_token=None, site_tokens=None, emerson_token=None):
    database = Path(database or os.environ.get('RELAY_DB', '/data/relay.db'))
    app_token = app_token or os.environ.get('RELAY_APP_TOKEN', '')
    site_tokens = site_tokens or json.loads(os.environ.get('RELAY_SITE_TOKENS', '{}'))
    # Opcional: sem RELAY_EMERSON_TOKEN a ponte Emerson fica desligada (503) e
    # o relay de formulários continua funcionando como antes.
    emerson_token = emerson_token if emerson_token is not None else os.environ.get('RELAY_EMERSON_TOKEN', '')
    if len(app_token) < 32 or not site_tokens or any(not str(k).isdigit() or int(k) < 1 or not isinstance(v, str) or len(v) < 32 for k, v in site_tokens.items()):
        raise RuntimeError('Configure tokens distintos com pelo menos 32 caracteres e IDs numéricos dos sites.')
    if emerson_token and len(emerson_token) < 32:
        raise RuntimeError('RELAY_EMERSON_TOKEN precisa ter pelo menos 32 caracteres.')
    tokens = [app_token, *site_tokens.values(), *([emerson_token] if emerson_token else [])]
    if len(set(tokens)) != len(tokens):
        raise RuntimeError('Cada credencial precisa ser diferente.')
    database.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect():
        db = sqlite3.connect(database, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    with connect() as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, site_id INTEGER NOT NULL, submission_id TEXT NOT NULL, payload TEXT NOT NULL, received_at TEXT NOT NULL DEFAULT (strftime(\'%Y-%m-%dT%H:%M:%fZ\',\'now\')), acked INTEGER NOT NULL DEFAULT 0, UNIQUE(site_id,submission_id))')
        db.execute('CREATE TABLE IF NOT EXISTS emerson_briefings (id INTEGER PRIMARY KEY AUTOINCREMENT, briefing_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime(\'%Y-%m-%dT%H:%M:%fZ\',\'now\')))')
        db.execute('CREATE TABLE IF NOT EXISTS emerson_questions (id INTEGER PRIMARY KEY AUTOINCREMENT, question_id TEXT NOT NULL UNIQUE, text TEXT NOT NULL, answer TEXT, created_at TEXT NOT NULL DEFAULT (strftime(\'%Y-%m-%dT%H:%M:%fZ\',\'now\')), answered_at TEXT)')
        db.execute('CREATE TABLE IF NOT EXISTS emerson_suggestions (id INTEGER PRIMARY KEY AUTOINCREMENT, suggestion_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime(\'%Y-%m-%dT%H:%M:%fZ\',\'now\')))')
        question_columns = {row[1] for row in db.execute('PRAGMA table_info(emerson_questions)')}
        for name, definition in {'context': "TEXT NOT NULL DEFAULT ''",
                                 'actions': "TEXT NOT NULL DEFAULT '[]'"}.items():
            if name not in question_columns:
                db.execute(f'ALTER TABLE emerson_questions ADD COLUMN {name} {definition}')
        db.execute('CREATE TABLE IF NOT EXISTS emerson_email_summaries (id INTEGER PRIMARY KEY AUTOINCREMENT, summary_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, review TEXT, created_at TEXT NOT NULL DEFAULT (strftime(\'%Y-%m-%dT%H:%M:%fZ\',\'now\')), reviewed_at TEXT)')
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    rate_lock = threading.Lock()
    rate = {}

    def authorize(value, token):
        if not value or not secrets.compare_digest(value.encode(), f'Bearer {token}'.encode()):
            raise HTTPException(401, 'Credencial inválida.')

    @app.middleware('http')
    async def limit_body(request: Request, call_next):
        # Limite também para transferências sem Content-Length.
        if request.method == 'POST':
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 64000:
                    return JSONResponse({'detail': 'Conteúdo muito grande.'}, status_code=413)
            request._body = bytes(body)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(RequestValidationError)
    async def validation(request, error):
        return JSONResponse({'detail': 'Dados inválidos.'}, status_code=422)

    @app.get('/health')
    def health():
        return {'ok': True}

    @app.post('/forms/{site_id}', status_code=202)
    def submit(site_id: int, payload: Submission, authorization: Annotated[str | None, Header()] = None,
               x_monitor_test: Annotated[str | None, Header()] = None):
        token = site_tokens.get(str(site_id))
        if not token:
            raise HTTPException(401, 'Credencial inválida.')
        authorize(authorization, token)
        with rate_lock:
            minute = int(time.time() // 60)
            stamp, count = rate.get(site_id, (minute, 0))
            count = count if stamp == minute else 0
            if count >= 30:
                raise HTTPException(429, 'Limite de envios atingido.', headers={'Retry-After': '60'})
            rate[site_id] = (minute, count + 1)
        if x_monitor_test:
            return {'accepted': True, 'test': True}  # nunca entra na fila comercial
        with connect() as db:
            db.execute('INSERT OR IGNORE INTO events(site_id,submission_id,payload) VALUES (?,?,?)',
                       (site_id, payload.submission_id, payload.model_dump_json()))
            event = db.execute('SELECT id,payload FROM events WHERE site_id=? AND submission_id=?', (site_id, payload.submission_id)).fetchone()
            if json.loads(event['payload']) != payload.model_dump():
                raise HTTPException(409, 'Este identificador já foi usado por outro envio.')
        return {'accepted': True, 'id': event['id']}

    @app.get('/events')
    def events(after: int = 0, authorization: Annotated[str | None, Header()] = None):
        authorize(authorization, app_token)
        with connect() as db:
            rows = db.execute('SELECT * FROM events WHERE acked=0 AND id>? ORDER BY id LIMIT 100', (after,)).fetchall()
        return [{'id': r['id'], 'site_id': r['site_id'], 'received_at': r['received_at'], **json.loads(r['payload'])} for r in rows]

    @app.post('/events/ack', status_code=204)
    def acknowledge(payload: Acknowledgement, authorization: Annotated[str | None, Header()] = None):
        authorize(authorization, app_token)
        with connect() as db:
            db.executemany('UPDATE events SET acked=1 WHERE id=?', [(identifier,) for identifier in payload.ids])

    # ---- Ponte Emerson ---------------------------------------------------
    # Emerson (nuvem) usa RELAY_EMERSON_TOKEN; o Monitor usa o token do
    # aplicativo. Conversa assíncrona: pergunta entra na fila, a resposta
    # aparece quando o Emerson responder e o Monitor sincronizar.

    def authorize_emerson(value):
        if not emerson_token:
            raise HTTPException(503, 'Ponte Emerson não configurada neste relay.')
        authorize(value, emerson_token)

    def authorize_app(value):
        if not emerson_token:
            raise HTTPException(503, 'Ponte Emerson não configurada neste relay.')
        authorize(value, app_token)

    def question_out(row):
        return {'id': row['id'], 'question_id': row['question_id'], 'text': row['text'],
                'context': _context_out(row['context']), 'answer': row['answer'],
                'actions': json.loads(row['actions'] or '[]'),
                'created_at': row['created_at'], 'answered_at': row['answered_at']}

    @app.post('/emerson/briefing', status_code=202)
    def publish_briefing(payload: Briefing, authorization: Annotated[str | None, Header()] = None):
        authorize_emerson(authorization)
        with connect() as db:
            db.execute('INSERT OR IGNORE INTO emerson_briefings(briefing_id,payload) VALUES (?,?)',
                       (payload.briefing_id, payload.model_dump_json()))
            row = db.execute('SELECT id,payload,created_at FROM emerson_briefings WHERE briefing_id=?',
                             (payload.briefing_id,)).fetchone()
            if json.loads(row['payload']) != payload.model_dump():
                raise HTTPException(409, 'Este identificador já foi usado por outro briefing.')
        return {'accepted': True, 'id': row['id'], 'created_at': row['created_at']}

    @app.get('/emerson/briefing/latest')
    def latest_briefing(authorization: Annotated[str | None, Header()] = None):
        authorize_app(authorization)
        with connect() as db:
            row = db.execute('SELECT id,payload,created_at FROM emerson_briefings ORDER BY id DESC LIMIT 1').fetchone()
        if not row:
            return None
        return {'id': row['id'], 'created_at': row['created_at'], **json.loads(row['payload'])}

    @app.post('/emerson/questions', status_code=202)
    def ask_question(payload: QuestionInput, authorization: Annotated[str | None, Header()] = None):
        authorize_app(authorization)
        with rate_lock:
            minute = int(time.time() // 60)
            stamp, count = rate.get('emerson-questions', (minute, 0))
            count = count if stamp == minute else 0
            if count >= 30:
                raise HTTPException(429, 'Limite de perguntas atingido.', headers={'Retry-After': '60'})
            rate['emerson-questions'] = (minute, count + 1)
        with connect() as db:
            db.execute('INSERT OR IGNORE INTO emerson_questions(question_id,text,context) VALUES (?,?,?)',
                       (payload.question_id, payload.text, _context_text(payload.context)))
            row = db.execute('SELECT * FROM emerson_questions WHERE question_id=?', (payload.question_id,)).fetchone()
            if row['text'] != payload.text or row['context'] != _context_text(payload.context):
                raise HTTPException(409, 'Este identificador já foi usado por outra pergunta.')
        return question_out(row)

    @app.get('/emerson/questions/pending')
    def pending_questions(authorization: Annotated[str | None, Header()] = None):
        authorize_emerson(authorization)
        with connect() as db:
            rows = db.execute('SELECT * FROM emerson_questions WHERE answer IS NULL ORDER BY id LIMIT 100').fetchall()
        return [question_out(row) for row in rows]

    @app.post('/emerson/questions/{question_id}/answer')
    def answer_question(question_id: str, payload: AnswerInput, authorization: Annotated[str | None, Header()] = None):
        authorize_emerson(authorization)
        with connect() as db:
            row = db.execute('SELECT * FROM emerson_questions WHERE question_id=?', (question_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Pergunta não encontrada.')
            actions_json = json.dumps([a.model_dump() for a in payload.actions], ensure_ascii=False)
            if row['answer'] is not None and (row['answer'] != payload.text
                                              or (row['actions'] or '[]') != actions_json):
                raise HTTPException(409, 'Esta pergunta já foi respondida.')
            if row['answer'] is None:
                db.execute("UPDATE emerson_questions SET answer=?, actions=?, answered_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE question_id=?",
                           (payload.text, actions_json, question_id))
                row = db.execute('SELECT * FROM emerson_questions WHERE question_id=?', (question_id,)).fetchone()
        return question_out(row)

    @app.get('/emerson/questions')
    def list_questions(authorization: Annotated[str | None, Header()] = None):
        authorize_app(authorization)
        with connect() as db:
            rows = db.execute('SELECT * FROM emerson_questions ORDER BY id DESC LIMIT 100').fetchall()
        return [question_out(row) for row in rows]

    @app.post('/emerson/suggestions', status_code=202)
    def publish_suggestion(payload: SuggestionInput, authorization: Annotated[str | None, Header()] = None):
        authorize_emerson(authorization)
        with connect() as db:
            db.execute('INSERT OR IGNORE INTO emerson_suggestions(suggestion_id,payload) VALUES (?,?)',
                       (payload.suggestion_id, payload.model_dump_json()))
            row = db.execute('SELECT id,payload,created_at FROM emerson_suggestions WHERE suggestion_id=?',
                             (payload.suggestion_id,)).fetchone()
            # Sugestões gravadas antes dos campos novos ganham os padrões na comparação.
            stored = {**SuggestionInput(suggestion_id=payload.suggestion_id,
                                        title=payload.title).model_dump(),
                      **json.loads(row['payload'])}
            if stored != payload.model_dump():
                raise HTTPException(409, 'Este identificador já foi usado por outra sugestão.')
        return {'accepted': True, 'id': row['id'], 'created_at': row['created_at']}

    @app.get('/emerson/suggestions')
    def list_suggestions(authorization: Annotated[str | None, Header()] = None):
        authorize_app(authorization)
        with connect() as db:
            rows = db.execute('SELECT id,payload,created_at FROM emerson_suggestions ORDER BY id DESC LIMIT 100').fetchall()
        return [{'id': r['id'], 'created_at': r['created_at'], **json.loads(r['payload'])} for r in rows]

    def summary_out(row):
        return {'id': row['id'], 'created_at': row['created_at'], 'reviewed_at': row['reviewed_at'],
                **json.loads(row['payload']),
                'review': json.loads(row['review']) if row['review'] else None}

    @app.post('/emerson/email-summaries', status_code=202)
    def submit_summaries(payload: EmailSummaryBatch, authorization: Annotated[str | None, Header()] = None):
        authorize_app(authorization)
        accepted = 0
        with connect() as db:
            for item in payload.items:
                existing = db.execute('SELECT payload FROM emerson_email_summaries WHERE summary_id=?',
                                      (item.summary_id,)).fetchone()
                if existing and json.loads(existing['payload']) != item.model_dump():
                    raise HTTPException(409, 'Este identificador já foi usado por outro resumo.')
                if not existing:
                    db.execute('INSERT INTO emerson_email_summaries(summary_id,payload) VALUES (?,?)',
                               (item.summary_id, item.model_dump_json()))
                    accepted += 1
        return {'accepted': accepted}

    @app.get('/emerson/email-summaries/pending')
    def pending_summaries(authorization: Annotated[str | None, Header()] = None):
        authorize_emerson(authorization)
        with connect() as db:
            rows = db.execute('SELECT * FROM emerson_email_summaries WHERE review IS NULL ORDER BY id LIMIT 100').fetchall()
        return [summary_out(row) for row in rows]

    @app.post('/emerson/email-summaries/{summary_id}/review')
    def review_summary(summary_id: str, payload: EmailReviewInput, authorization: Annotated[str | None, Header()] = None):
        authorize_emerson(authorization)
        with connect() as db:
            row = db.execute('SELECT * FROM emerson_email_summaries WHERE summary_id=?', (summary_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Resumo não encontrado.')
            if row['review'] and json.loads(row['review']) != payload.model_dump():
                raise HTTPException(409, 'Este resumo já foi reanalisado.')
            if not row['review']:
                db.execute("UPDATE emerson_email_summaries SET review=?, reviewed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE summary_id=?",
                           (payload.model_dump_json(), summary_id))
                row = db.execute('SELECT * FROM emerson_email_summaries WHERE summary_id=?', (summary_id,)).fetchone()
        return summary_out(row)

    @app.get('/emerson/email-reviews')
    def list_reviews(authorization: Annotated[str | None, Header()] = None):
        authorize_app(authorization)
        with connect() as db:
            rows = db.execute('SELECT * FROM emerson_email_summaries WHERE review IS NOT NULL ORDER BY id DESC LIMIT 100').fetchall()
        return [summary_out(row) for row in rows]

    return app
