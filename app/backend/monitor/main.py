import json
import os
import secrets
import socket
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx
import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.schema import CreateTable, CreateIndex
from sqlmodel import Session, SQLModel, create_engine, select

from . import ai, replies, voice as voice_module, assistant, connected, gcal, inbox, knowledge, mail, prefs, social, storage, reminders, agenda_api, sites, forms, emerson, triage, prep, demand_files, leads
from .models import AiJob, Demand, Email, EmailAccount, EmailAnalysis, EmailDraft, EmailStyle, SentEmail, Event, Setting, Suggestion, as_utc, now
from .models import Conversation, ChatTurn, AssistantRule, Reminder
from .secrets_store import KeyringStore, MemoryStore, SecretError
from .llm_runtime import ModelRuntime

VERSION = '0.14.0-alpha.3'
Stage = Literal['novo', 'qualificacao', 'preparar_proposta', 'proposta_enviada', 'aguardando_retorno', 'acompanhar', 'concluida', 'ganho', 'perdido']


class DemandInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    front_id: int = Field(ge=1, le=104)
    contact: str = Field(default='', max_length=200)
    channel: Literal['manual', 'email', 'formulario', 'instagram', 'whatsapp', 'emerson', 'agenda', 'crm'] = 'manual'
    origin_kind: Literal['manual', 'email', 'emerson', 'formulario', 'instagram', 'whatsapp', 'agenda', 'crm'] = 'manual'
    stage: Stage = 'novo'
    priority: Literal['normal', 'alta'] = 'normal'
    due: date | None = None
    next_action: str = Field(default='', max_length=2000)
    return_date: date | None = None
    summary: str = Field(default='', max_length=6000)
    origin_ref: str = Field(default='', max_length=120, pattern=r'^((email|form|instagram|crm|agenda):[\w:.-]+)?$')

    @model_validator(mode='after')
    def validate_demand(self):
        if self.front_id not in (1, 2, 3, 4, 101, 102, 103, 104):
            raise ValueError('Frente desconhecida.')
        self.title = self.title.strip()
        if not self.title:
            raise ValueError('Informe um título.')
        if self.stage == 'acompanhar' and not self.return_date:
            raise ValueError('A etapa Acompanhar exige data de retorno.')
        return self


class SettingsInput(BaseModel):
    model: str | None = Field(default=None, min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_.:/-]+$')
    priority_senders: list[str] | None = Field(default=None, max_length=100)
    keep_model_warm: bool | None = None
    triage_auto: bool | None = None
    triage_mark_imap: bool | None = None


class ModelInput(BaseModel):
    model: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_.:/-]+$')


class AccountInput(BaseModel):
    front_id: int = Field(ge=1, le=4)
    address: str = Field(min_length=3, max_length=200, pattern=r'^[^@\s]+@[^@\s]+$')
    host: str = Field(min_length=1, max_length=200, pattern=r'^[a-zA-Z0-9.-]+$')
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=500)


class CorrectionInput(BaseModel):
    value: Literal['importante', 'nao_importante']


class CalendarClientInput(BaseModel):
    client_id: str = Field(min_length=10, max_length=200, pattern=r'^[a-zA-Z0-9_.-]+$')
    client_secret: str = Field(min_length=6, max_length=200)


class StorageInput(BaseModel):
    files_dir: str = Field(min_length=1, max_length=400)


def preserve_identifiers(connection, models):
    for model in models:
        table = model.__table__
        definition = connection.execute(text('SELECT sql FROM sqlite_master WHERE type=\'table\' AND name=:name'), {'name': table.name}).scalar()
        if definition and 'AUTOINCREMENT' not in definition.upper():
            columns = {row[1] for row in connection.execute(text(f'PRAGMA table_info("{table.name}")'))}
            if columns != set(table.columns.keys()):
                raise RuntimeError('Esquema incompatível; migração dos identificadores cancelada.')
            previous = f'{table.name}_before_stable_ids'
            connection.execute(text(f'ALTER TABLE "{table.name}" RENAME TO "{previous}"'))
            connection.execute(CreateTable(table))
            names = ', '.join(f'"{name}"' for name in table.columns.keys())
            connection.execute(text(f'INSERT INTO "{table.name}" ({names}) SELECT {names} FROM "{previous}"'))
            connection.execute(text(f'DROP TABLE "{previous}"'))
            for index in table.indexes:
                connection.execute(CreateIndex(index))


def migrate(engine):
    """Migrações versionadas; cada mudança de esquema acrescenta uma versão."""
    with engine.begin() as connection:
        connection.execute(text('PRAGMA journal_mode=WAL'))
        connection.execute(text('CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)'))
    SQLModel.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text('BEGIN IMMEDIATE'))
        # Protótipos locais já podem ter as tabelas de chat sem AUTOINCREMENT.
        # Recria atomicamente, preservando IDs e mensagens, para respostas atrasadas
        # nunca encontrarem uma conversa nova com o mesmo identificador.
        preserve_identifiers(connection, (Conversation, ChatTurn, AssistantRule))
        # Versão 2: origem e autoria das demandas (tabelas de e-mail vêm do create_all).
        columns = {row[1] for row in connection.execute(text('PRAGMA table_info(demand)'))}
        if 'origin_ref' not in columns:
            connection.execute(text("ALTER TABLE demand ADD COLUMN origin_ref VARCHAR NOT NULL DEFAULT ''"))
        if 'created_by' not in columns:
            connection.execute(text("ALTER TABLE demand ADD COLUMN created_by VARCHAR NOT NULL DEFAULT 'usuario'"))
        if 'sent_status' not in {row[1] for row in connection.execute(text('PRAGMA table_info(emailaccount)'))}:
            connection.execute(text("ALTER TABLE emailaccount ADD COLUMN sent_status VARCHAR NOT NULL DEFAULT ''"))
        reminder_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(reminder)'))}
        if 'revision' not in reminder_columns:
            connection.execute(text('ALTER TABLE reminder ADD COLUMN revision INTEGER NOT NULL DEFAULT 0'))
        social_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(socialprofile)'))}
        for name, definition in {'method': "VARCHAR NOT NULL DEFAULT 'api'", 'browser_path': "VARCHAR NOT NULL DEFAULT ''",
                                 'auto_demands': 'BOOLEAN NOT NULL DEFAULT 0', 'enabled': 'BOOLEAN NOT NULL DEFAULT 1',
                                 'comments_detail': "VARCHAR NOT NULL DEFAULT ''", 'browser_since': 'DATETIME',
                                 'metrics_complete': 'BOOLEAN NOT NULL DEFAULT 1'}.items():
            if name not in social_columns:
                connection.execute(text(f'ALTER TABLE socialprofile ADD COLUMN {name} {definition}'))
        # Versão 16: triagem automática (lido/demanda/decisão + regras
        # aprendidas em triagerule/triagelog via create_all) e origem
        # padronizada das demandas (manual/e-mail/Emerson/CRM futuro).
        demand_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(demand)'))}
        for name, definition in {'origin_kind': "VARCHAR NOT NULL DEFAULT 'manual'",
                                 'feedback': "VARCHAR NOT NULL DEFAULT ''"}.items():
            if name not in demand_columns:
                connection.execute(text(f'ALTER TABLE demand ADD COLUMN {name} {definition}'))
        email_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(email)'))}
        for name, definition in {'monitor_read': 'BOOLEAN NOT NULL DEFAULT 0',
                                 'read_at': 'DATETIME',
                                 'triage_status': "VARCHAR NOT NULL DEFAULT ''",
                                 'imap_seen': 'BOOLEAN NOT NULL DEFAULT 0'}.items():
            if name not in email_columns:
                connection.execute(text(f'ALTER TABLE email ADD COLUMN {name} {definition}'))
        preserve_identifiers(connection, (Demand, Reminder))
        skill_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(assistantskill)'))}
        for name in ('source_markdown', 'source_name'):
            if name not in skill_columns:
                connection.execute(text(f"ALTER TABLE assistantskill ADD COLUMN {name} VARCHAR NOT NULL DEFAULT ''"))
        # Versão 14: agenda unificada (agendaevent via create_all), fila local do
        # Emerson (contexto/ações nas perguntas) e cards de ação expandidos.
        question_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(emersonquestion)'))}
        for name, definition in {'context': "VARCHAR NOT NULL DEFAULT ''",
                                 'answer_actions': "VARCHAR NOT NULL DEFAULT '[]'"}.items():
            if name not in question_columns:
                connection.execute(text(f'ALTER TABLE emersonquestion ADD COLUMN {name} {definition}'))
        suggestion_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(emersonsuggestion)'))}
        for name, definition in {'email_to': "VARCHAR NOT NULL DEFAULT ''",
                                 'email_subject': "VARCHAR NOT NULL DEFAULT ''",
                                 'email_body': "VARCHAR NOT NULL DEFAULT ''",
                                 'context': "VARCHAR NOT NULL DEFAULT ''",
                                 'result': "VARCHAR NOT NULL DEFAULT ''",
                                 'event_id': 'INTEGER'}.items():
            if name not in suggestion_columns:
                connection.execute(text(f'ALTER TABLE emersonsuggestion ADD COLUMN {name} {definition}'))
        # Versão 15: central de notificações (severidade/origem/destino).
        notice_columns = {row[1] for row in connection.execute(text('PRAGMA table_info(notice)'))}
        for name, definition in {'severity': "VARCHAR NOT NULL DEFAULT 'info'",
                                 'front_id': 'INTEGER',
                                 'source_type': "VARCHAR NOT NULL DEFAULT ''",
                                 'source_ref': "VARCHAR NOT NULL DEFAULT ''",
                                 'action_page': "VARCHAR NOT NULL DEFAULT ''",
                                 'dismissed_at': 'DATETIME',
                                 'whatsapp_status': "VARCHAR NOT NULL DEFAULT ''"}.items():
            if name not in notice_columns:
                connection.execute(text(f'ALTER TABLE notice ADD COLUMN {name} {definition}'))
        for version in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16):  # 13: ponte; 14: agenda; 15: notificações; 16: triagem
            connection.execute(text('INSERT OR IGNORE INTO schema_migrations VALUES (:v)'), {'v': version})


def seed_demo(db: Session):
    today = date.today()
    for i, (title, stage, front) in enumerate([
        ('Preparar proposta para Ana', 'preparar_proposta', 1),
        ('Revisar briefing do projeto', 'qualificacao', 2),
        ('Atualizar apresentação comercial', 'novo', 3),
        ('Retornar sobre proposta enviada', 'acompanhar', 4),
    ]):
        db.add(Demand(title=title, stage=stage, front_id=front, due=today + timedelta(days=i // 2),
                      return_date=today if stage == 'acompanhar' else None,
                      priority='alta' if i == 0 else 'normal', contact='Contato de demonstração',
                      summary='Registro fictício para explorar o Monitor.'))
    samples = [
        (1, 'Ana Souza <ana@cliente.example>', 'Orçamento para novo projeto',
         'Olá, Marcos! Gostaria de receber um orçamento para nosso novo projeto. Preciso da proposta até sexta.',
         'orcamento', 'acao', 'Pedido de orçamento com prazo.', 'Enviar proposta para Ana'),
        (2, 'Pedro Lima <pedro@cliente.example>', 'Briefing e referências',
         'Segue o briefing para revisão. Podemos alinhar os detalhes na próxima conversa?',
         'cliente', 'importante', 'Cliente enviou material para revisão.', 'Revisar o briefing'),
        (3, 'Boletim de design <newsletter@boletim.example>', 'Referências da semana',
         'Uma seleção de novidades e referências para sua leitura.',
         'publicidade', 'info', 'Boletim informativo.', None),
        (4, 'Carla Dias <carla@fornecedor.example>', 'Sobre a entrega do material',
         'Oi! Acho que conseguimos entregar na semana que vem, mas ainda preciso confirmar.',
         'fornecedor', 'revisar', 'Data ambígua, confira o prazo.', None),
    ]
    for front, sender, subject, body, category, importance, reason, action in samples:
        account = EmailAccount(front_id=front, address=f'contato@{('rochacomercial', 'nextlink', 'carteirapronta', 'webq')[front - 1]}.example', host='imap.example',
                               username=f'contato@{('rochacomercial', 'nextlink', 'carteirapronta', 'webq')[front - 1]}.example', keyring_ref='demo', status='demonstracao')
        db.add(account)
        db.flush()
        message = Email(account_id=account.id, message_id=f'<demo-{front}@example>', sender=sender, subject=subject,
                        recipients=account.address, date=now() - timedelta(hours=front * 3), body_text=body,
                        analysis_status='analisado', bulk=category == 'publicidade')
        db.add(message)
        db.flush()
        analysis = EmailAnalysis(email_id=message.id, categoria=category, importancia=importance, motivo=reason,
                                 resumo=body[:240], acao_sugerida=action, criar_demanda=importance == 'acao',
                                 confianca=0.9, modelo='demonstração', provisional=False,
                                 prazo_texto='sexta' if front == 1 else 'semana que vem' if front == 4 else None,
                                 prazo_iso=today + timedelta(days=(4 - today.weekday()) % 7 or 7) if front == 1 else None,
                                 trecho_prazo='Preciso da proposta até sexta.' if front == 1 else None)
        db.add(analysis)
        inbox.upsert_suggestion(db, message, analysis, front)
    db.add(Setting(key='demo_seeded', value='1'))
    db.commit()


def create_app(data_dir: Path | None = None, token: str | None = None, demo: bool | None = None,
               secret_store=None, connector=mail.connect, default_files_dir: str | None = None, workers: bool = False,
               voice_engine=None, voice_transport=None, voice_installed=None):
    folder = data_dir or Path(os.environ.get('LOCALAPPDATA', str(Path.home() / '.local/share'))) / 'Monitor'
    folder.mkdir(parents=True, exist_ok=True)
    demo = os.getenv('MONITOR_DEMO') == '1' if demo is None else demo
    # Banco de demonstração separado: dados fictícios nunca se misturam aos reais.
    database = folder / ('demo.db' if demo else 'monitor.db')
    engine = create_engine(f'sqlite:///{database}', connect_args={'check_same_thread': False, 'timeout': 15})
    session_token = token or secrets.token_urlsafe(32)
    security = HTTPBearer(auto_error=False)
    vault = secret_store or (MemoryStore() if demo else KeyringStore())
    scheduler = None
    model_runtime = ModelRuntime(engine, ai.DEFAULT_MODEL, ai.OLLAMA)
    voice = voice_module.Voice(folder, voice_engine, voice_transport, voice_installed)

    def authorize(credentials: HTTPAuthorizationCredentials | None = Depends(security)):
        if not credentials or not secrets.compare_digest(credentials.credentials, session_token):
            raise HTTPException(401, 'Sessão inválida.')

    def session():
        with Session(engine) as db:
            yield db

    def files_dir(db: Session) -> tuple[Path | None, str | None]:
        saved = inbox.setting(db, 'files_dir')
        if saved:
            return Path(saved), 'configuracao'
        return (Path(default_files_dir), 'instalador') if default_files_dir else (None, None)

    def backup_if_due():
        if demo:
            return
        with Session(engine) as db:
            target, _ = files_dir(db)
        if target and target.is_dir() and storage.last_backup(target) != date.today().isoformat():
            try:
                storage.backup(database, target)
            except storage.StorageError:
                pass

    def learn_writing():
        # Enviados e perfil de escrita: leitura somente, a cada 30 minutos.
        inbox.sync_sent_all(engine, vault, connector)
        replies.learn_all(engine)

    @asynccontextmanager
    async def lifespan(app):
        nonlocal scheduler
        migrate(engine)
        assistant.assistant_records.reset_interrupted(engine)
        with Session(engine) as db:
            if demo and not db.get(Setting, 'demo_seeded'):
                seed_demo(db)
        inbox.reset_interrupted(engine)
        if workers:
            from apscheduler.schedulers.background import BackgroundScheduler
            from apscheduler.triggers.interval import IntervalTrigger
            scheduler = BackgroundScheduler(job_defaults={'coalesce': True, 'max_instances': 1, 'misfire_grace_time': 60})
            start = datetime.now() + timedelta(seconds=8)
            scheduler.add_job(lambda: reminders.generate(engine, demo=demo), IntervalTrigger(seconds=10), next_run_time=start)
            scheduler.add_job(voice.unload_idle, IntervalTrigger(minutes=5), next_run_time=start + timedelta(minutes=5))
            if not demo:
                scheduler.add_job(model_runtime.launch, IntervalTrigger(minutes=10), next_run_time=start, id='model-preload')
                scheduler.add_job(lambda: sites.check_all(engine), IntervalTrigger(minutes=2), next_run_time=start + timedelta(seconds=2))
                scheduler.add_job(lambda: forms.sync(engine, vault), IntervalTrigger(minutes=1), next_run_time=start + timedelta(seconds=4))
                scheduler.add_job(lambda: emerson.sync(engine, vault), IntervalTrigger(minutes=1), next_run_time=start + timedelta(seconds=6))
                scheduler.add_job(lambda: inbox.sync_all(engine, vault, connector), IntervalTrigger(minutes=2), next_run_time=start)
                scheduler.add_job(lambda: inbox.process_queue(engine), IntervalTrigger(seconds=20), next_run_time=start)
                scheduler.add_job(lambda: triage.run_pending(engine, vault, connector), IntervalTrigger(minutes=1), next_run_time=start + timedelta(seconds=10))
                scheduler.add_job(lambda: prep.run_local(engine), IntervalTrigger(minutes=30), next_run_time=start + timedelta(seconds=20))
                scheduler.add_job(learn_writing, IntervalTrigger(minutes=30), next_run_time=start + timedelta(seconds=45))
                scheduler.add_job(lambda: gcal.sync(engine, vault), IntervalTrigger(minutes=2), next_run_time=start + timedelta(seconds=12))
                scheduler.add_job(lambda: social.sync(engine, vault), IntervalTrigger(minutes=15), next_run_time=start + timedelta(seconds=20), id='social-15min')
                scheduler.add_job(backup_if_due, IntervalTrigger(hours=3), next_run_time=start + timedelta(seconds=30))
            scheduler.start()
        yield
        if scheduler:
            scheduler.shutdown(wait=False)
        engine.dispose()

    app = FastAPI(title='Monitor', lifespan=lifespan, dependencies=[Depends(authorize)], docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=['http://localhost:1420', 'http://127.0.0.1:1420', 'http://tauri.localhost', 'https://tauri.localhost', 'tauri://localhost'], allow_methods=['GET', 'POST', 'PUT', 'DELETE'], allow_headers=['Authorization', 'Content-Type'])
    app.state.token = session_token
    app.state.engine = engine
    app.state.vault = vault
    app.state.voice = voice
    app.state.model_runtime = model_runtime
    app.state.open_browser = gcal.webbrowser.open
    app.include_router(agenda_api.router(engine, session, demo, vault))
    app.include_router(sites.router(engine, session, demo))
    app.include_router(forms.router(engine, session, vault, demo))
    app.include_router(emerson.router(engine, session, vault, demo))
    app.include_router(social.router(engine, session, vault, demo))
    app.include_router(replies.router(engine, session, vault, connector, demo))
    app.include_router(voice_module.router(voice, session, demo))
    app.include_router(assistant.router(engine, session, vault=vault, demo=demo))
    app.include_router(triage.router(engine, session, vault, demo, connector))
    app.include_router(demand_files.router(engine, session, files_dir, demo))
    app.include_router(leads.router(engine, session, demo))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        # Pydantic includes rejected field values by default, including passwords.
        return JSONResponse(status_code=422, content={'detail': [
            {'loc': list(item['loc']), 'msg': item['msg'], 'type': item['type']}
            for item in error.errors()
        ]})

    @app.get('/health')
    def health():
        return {'ok': True, 'demo': demo, 'version': VERSION}

    # ---- Demandas -------------------------------------------------------

    @app.get('/demands')
    def demands(db: Session = Depends(session)):
        return db.exec(select(Demand).order_by(Demand.id.desc())).all()

    def push_calendar():
        # Leva a mudança para o Google Agenda sem prender a resposta; sem conta conectada não faz nada.
        if not demo and vault.get(gcal.TOKEN_REF):
            threading.Thread(target=gcal.sync, args=(engine, vault), daemon=True).start()

    def close_suggestion(db: Session, item: Demand):
        reminders.link_demand(db, item)
        if item.origin_ref.startswith('email:'):
            pending = db.exec(select(Suggestion).where(Suggestion.email_id == int(item.origin_ref[6:]), Suggestion.status == 'pendente')).first()
            if pending:
                pending.status, pending.demand_id = 'aceita', item.id
                db.add(pending)

    @app.post('/demands', status_code=201)
    def create(payload: DemandInput, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        if payload.origin_ref.startswith('email:'):
            duplicate = forms.demand_for_email(db, db.get(Email, int(payload.origin_ref[6:])), payload.front_id)
            if duplicate:
                pending = db.exec(select(Suggestion).where(Suggestion.email_id == int(payload.origin_ref[6:]), Suggestion.status == 'pendente')).first()
                if pending:
                    pending.status, pending.demand_id = 'aceita', duplicate.id
                    db.add(pending)
                db.commit()
                db.refresh(duplicate)
                return duplicate
        item = Demand(**payload.model_dump())
        db.add(item)
        db.flush()
        origin = 'Demanda criada pelo usuário a partir de um e-mail.' if item.origin_ref else 'Demanda criada pelo usuário.'
        db.add(Event(demand_id=item.id, description=origin))
        close_suggestion(db, item)
        db.commit()
        db.refresh(item)
        push_calendar()
        return item

    @app.put('/demands/{identifier}')
    def update(identifier: int, payload: DemandInput, db: Session = Depends(session)):
        item = db.get(Demand, identifier)
        if not item:
            raise HTTPException(404, 'Demanda não encontrada.')
        values = payload.model_dump(exclude={'origin_ref'})
        changes = [key for key, value in values.items() if getattr(item, key) != value]
        previous_stage = item.stage
        for key, value in values.items():
            setattr(item, key, value)
        if changes:
            description = f'Etapa: {previous_stage} → {item.stage}.' if 'stage' in changes else 'Dados da demanda atualizados.'
            db.add(Event(demand_id=identifier, description=description))
        db.add(item)
        if item.stage in ('ganho', 'perdido'):
            from .models import Reminder
            for reminder in db.exec(select(Reminder).where(Reminder.demand_id == identifier, Reminder.status.in_(('pendente', 'disparado')))).all():
                reminder.status = 'concluido'
                reminders.withdraw_notices(db, reminder.id)
                db.add(reminder)
        db.commit()
        db.refresh(item)
        push_calendar()
        return item

    @app.delete('/demands/{identifier}', status_code=204)
    def delete(identifier: int, db: Session = Depends(session)):
        item = db.get(Demand, identifier)
        if not item:
            raise HTTPException(404, 'Demanda não encontrada.')
        for event in db.exec(select(Event).where(Event.demand_id == identifier)).all():
            db.delete(event)
        from .models import Reminder
        for reminder in db.exec(select(Reminder).where(Reminder.demand_id == identifier)).all():
            reminder.status = 'cancelado'
            reminder.demand_id = None
            reminders.withdraw_notices(db, reminder.id)
            db.add(reminder)
        db.delete(item)
        db.commit()
        push_calendar()

    @app.get('/demands/{identifier}/events')
    def events(identifier: int, db: Session = Depends(session)):
        items = db.exec(select(Event).where(Event.demand_id == identifier).order_by(Event.id.desc())).all()
        return [{**item.model_dump(), 'created_at': as_utc(item.created_at)} for item in items]

    # ---- Configurações e IA local ---------------------------------------

    @app.get('/settings')
    def settings(db: Session = Depends(session)):
        return {'model': inbox.setting(db, 'model', ai.DEFAULT_MODEL), 'priority_senders': inbox.priority_senders(db),
                'keep_model_warm': inbox.setting(db, 'keep_model_warm', 'true') == 'true',
                'triage_auto': triage.auto_enabled(db),
                'triage_mark_imap': triage.mark_imap_enabled(db)}

    @app.put('/settings')
    def save_settings(payload: SettingsInput, background: BackgroundTasks, db: Session = Depends(session)):
        if payload.model is not None:
            db.merge(Setting(key='model', value=payload.model))
        if payload.priority_senders is not None:
            cleaned = sorted({value.strip().lower()[:200] for value in payload.priority_senders if value.strip()})
            db.merge(Setting(key='priority_senders', value=json.dumps(cleaned)))
        if payload.keep_model_warm is not None:
            db.merge(Setting(key='keep_model_warm', value=str(payload.keep_model_warm).lower()))
        if payload.triage_auto is not None:
            db.merge(Setting(key='triage_auto', value=str(payload.triage_auto).lower()))
        if payload.triage_mark_imap is not None:
            db.merge(Setting(key='triage_mark_imap', value=str(payload.triage_mark_imap).lower()))
        db.commit()
        if workers and not demo and (payload.model is not None or payload.keep_model_warm is True):
            background.add_task(model_runtime.launch)
        return settings(db)

    @app.get('/ollama/runtime')
    def runtime_status():
        return model_runtime.status()

    @app.post('/ollama/warm')
    def prepare_model():
        if demo:
            raise HTTPException(409, 'A pré-carga de modelos reais fica indisponível na demonstração.')
        return model_runtime.prepare(force=True)

    @app.get('/ollama')
    async def ollama():
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                version = await client.get(f'{ai.OLLAMA}/api/version')
                version.raise_for_status()
                tags = await client.get(f'{ai.OLLAMA}/api/tags')
                tags.raise_for_status()
                return {'available': True, 'models': [m['name'] for m in tags.json().get('models', [])]}
        except (httpx.HTTPError, ValueError, KeyError):
            return {'available': False, 'models': []}

    @app.post('/ollama/pull')
    async def pull(payload: ModelInput):
        async def stream():
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=5), trust_env=False) as client:
                    async with client.stream('POST', f'{ai.OLLAMA}/api/pull', json={'model': payload.model}) as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if line:
                                yield line + '\n'
            except httpx.HTTPError:
                yield json.dumps({'error': 'Não foi possível baixar o modelo. Verifique o Ollama e o nome informado.'}) + '\n'
        return StreamingResponse(stream(), media_type='application/x-ndjson')

    # ---- Contas de e-mail ------------------------------------------------

    def account_out(account: EmailAccount):
        return {'id': account.id, 'front_id': account.front_id, 'address': account.address, 'host': account.host,
                'port': account.port, 'username': account.username, 'status': account.status,
                'status_detail': account.status_detail, 'last_sync': as_utc(account.last_sync)}

    def real_accounts_only():
        if demo:
            raise HTTPException(409, 'Contas reais ficam indisponíveis no modo de demonstração.')

    @app.get('/email-accounts')
    def accounts(db: Session = Depends(session)):
        return [account_out(account) for account in db.exec(select(EmailAccount).order_by(EmailAccount.id)).all()]

    @app.post('/email-accounts/test')
    def test_account(payload: AccountInput):
        real_accounts_only()
        try:
            mail.check_login(payload.host, payload.port, payload.username, payload.password, connector)
        except mail.MailError as error:
            raise HTTPException(400, str(error)) from None
        return {'ok': True}

    @app.post('/email-accounts', status_code=201)
    def add_account(payload: AccountInput, db: Session = Depends(session)):
        real_accounts_only()
        if db.exec(select(EmailAccount).where(EmailAccount.address == payload.address.lower())).first():
            raise HTTPException(409, 'Esta conta já está cadastrada.')
        try:
            mail.check_login(payload.host, payload.port, payload.username, payload.password, connector)
        except mail.MailError as error:
            raise HTTPException(400, str(error)) from None
        reference = f'imap:{payload.address.lower()}'
        try:
            vault.set(reference, payload.password)
        except SecretError as error:
            raise HTTPException(500, str(error)) from None
        account = EmailAccount(front_id=payload.front_id, address=payload.address.lower(), host=payload.host.lower(),
                               port=payload.port, username=payload.username, keyring_ref=reference)
        db.add(account)
        db.commit()
        db.refresh(account)
        return account_out(account)

    @app.delete('/email-accounts/{identifier}', status_code=204)
    def remove_account(identifier: int, db: Session = Depends(session)):
        real_accounts_only()
        account = db.get(EmailAccount, identifier)
        if not account:
            raise HTTPException(404, 'Conta não encontrada.')
        # Remove só os registros locais; nada é alterado no servidor de e-mail.
        for message in db.exec(select(Email).where(Email.account_id == identifier)).all():
            if row := db.get(EmailAnalysis, message.id):
                db.delete(row)
            for row in db.exec(select(AiJob).where(AiJob.ref_id == message.id)).all():
                db.delete(row)
            for row in db.exec(select(Suggestion).where(Suggestion.email_id == message.id, Suggestion.status == 'pendente')).all():
                db.delete(row)
            if row := db.get(EmailDraft, message.id):
                db.delete(row)
            db.delete(message)
        for row in db.exec(select(SentEmail).where(SentEmail.account_id == identifier)).all():
            db.delete(row)
        if row := db.get(EmailStyle, identifier):
            db.delete(row)
        vault.delete(account.keyring_ref)
        db.delete(account)
        db.commit()

    @app.post('/emails/sync')
    def sync_now():
        real_accounts_only()
        created = inbox.sync_all(engine, vault, connector)
        threading.Thread(target=lambda: (inbox.process_queue(engine),
                                         triage.run_pending(engine, vault, connector)), daemon=True).start()
        threading.Thread(target=learn_writing, daemon=True).start()
        return {'new': created}

    # ---- E-mails, correções e sugestões ----------------------------------

    @app.get('/emails')
    def emails(db: Session = Depends(session)):
        messages = db.exec(select(Email).order_by(Email.date.desc(), Email.id.desc()).limit(300)).all()
        fronts = {account.id: account for account in db.exec(select(EmailAccount)).all()}
        linked = {d.origin_ref: d.id for d in db.exec(select(Demand).where(Demand.origin_ref != '')).all()}
        pending = {s.email_id: s.id for s in db.exec(select(Suggestion).where(Suggestion.status == 'pendente')).all()}
        result = []
        for message in messages:
            analysis = db.get(EmailAnalysis, message.id)
            account = fronts.get(message.account_id)
            result.append({
                'id': message.id, 'account_id': message.account_id, 'account': account.address if account else '',
                'front_id': account.front_id if account else 1, 'sender': message.sender, 'subject': message.subject,
                'date': as_utc(message.date), 'body': message.body_text, 'has_attachments': message.has_attachments,
                'analysis_status': message.analysis_status, 'analysis': analysis.model_dump(exclude={'email_id'}) if analysis else None,
                'demand_id': linked.get(f'email:{message.id}'), 'suggestion_id': pending.get(message.id),
                'monitor_read': message.monitor_read, 'triage_status': message.triage_status,
                'imap_seen': message.imap_seen,
            })
        return result

    @app.post('/emails/{identifier}/correction')
    def correct(identifier: int, payload: CorrectionInput, db: Session = Depends(session)):
        analysis = db.get(EmailAnalysis, identifier)
        if not analysis:
            raise HTTPException(404, 'E-mail não encontrado.')
        analysis.correcao = payload.value
        if payload.value == 'importante':
            if analysis.importancia in ('info', 'revisar'):
                analysis.importancia = 'importante'
        else:
            analysis.importancia = 'info'
            for row in db.exec(select(Suggestion).where(Suggestion.email_id == identifier, Suggestion.status == 'pendente')).all():
                row.status = 'descartada'
                db.add(row)
        db.add(analysis)
        db.commit()
        return {'importancia': analysis.importancia, 'correcao': analysis.correcao}

    def suggestion_out(item: Suggestion):
        return {**item.model_dump(), 'created_at': as_utc(item.created_at)}

    @app.get('/suggestions')
    def suggestions(db: Session = Depends(session)):
        return [suggestion_out(item) for item in db.exec(select(Suggestion).where(Suggestion.status == 'pendente').order_by(Suggestion.id.desc())).all()]

    def pending_suggestion(identifier: int, db: Session) -> Suggestion:
        item = db.get(Suggestion, identifier)
        if not item or item.status != 'pendente':
            raise HTTPException(404, 'Sugestão não encontrada.')
        return item

    @app.post('/suggestions/{identifier}/accept', status_code=201)
    def accept(identifier: int, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        item = pending_suggestion(identifier, db)
        duplicate = forms.demand_for_email(db, db.get(Email, item.email_id), item.front_id)
        if duplicate:
            item.status, item.demand_id = 'aceita', duplicate.id
            db.add(item)
            db.commit()
            db.refresh(duplicate)
            return duplicate
        demand = Demand(title=item.title, front_id=item.front_id, contact=item.contact, channel='email',
                        due=item.due, summary=item.summary, origin_ref=f'email:{item.email_id}', origin_kind='email', created_by='ia')
        db.add(demand)
        db.flush()
        db.add(Event(demand_id=demand.id, description='Demanda sugerida pela análise do e-mail e aceita pelo usuário.'))
        reminders.link_demand(db, demand)
        item.status, item.demand_id = 'aceita', demand.id
        db.add(item)
        db.commit()
        db.refresh(demand)
        push_calendar()
        return demand

    @app.post('/suggestions/{identifier}/dismiss', status_code=204)
    def dismiss(identifier: int, db: Session = Depends(session)):
        item = pending_suggestion(identifier, db)
        item.status = 'descartada'
        db.add(item)
        db.commit()

    @app.get('/ai/status')
    def ai_status(db: Session = Depends(session)):
        jobs = db.exec(select(AiJob.status)).all()
        return {'pending': sum(status in ('pendente', 'processando') for status in jobs), 'failed': jobs.count('erro')}

    @app.get('/preferences')
    def preferences(db: Session = Depends(session)):
        return prefs.read(db)

    @app.put('/preferences')
    def save_preferences(payload: prefs.Preferences, db: Session = Depends(session)):
        saved = prefs.save(db, payload)
        push_calendar()  # o nome da frente aparece no título dos eventos
        return saved

    # ---- Assistente ---------------------------------------------------------

    @app.post('/assistant/chat')
    def chat(payload: assistant.ChatInput, db: Session = Depends(session)):
        if payload.messages[-1].role != 'user':
            raise HTTPException(400, 'A última mensagem deve ser uma pergunta.')
        model = inbox.setting(db, 'model', ai.DEFAULT_MODEL)
        data = assistant.context(db, date.today()) if payload.mode == 'work' else ''
        history = [message.model_dump() for message in payload.messages[-12:]]
        return StreamingResponse(assistant.stream(model, data, history, mode=payload.mode), media_type='application/x-ndjson')

    # ---- Google Agenda ------------------------------------------------------

    def real_calendar_only():
        if demo:
            raise HTTPException(409, 'A agenda fica indisponível no modo de demonstração.')

    @app.get('/calendar')
    def calendar(db: Session = Depends(session)):
        return gcal.status(db, vault)

    @app.put('/calendar/client')
    def calendar_client(payload: CalendarClientInput, db: Session = Depends(session)):
        real_calendar_only()
        try:
            vault.set(gcal.SECRET_REF, payload.client_secret.strip())
        except SecretError as error:
            raise HTTPException(500, str(error)) from None
        db.merge(Setting(key='google_client_id', value=payload.client_id))
        db.commit()
        return gcal.status(db, vault)

    @app.post('/calendar/connect')
    def calendar_connect():
        real_calendar_only()
        try:
            gcal.start_authorization(engine, vault, app.state.open_browser)
        except gcal.CalendarError as error:
            raise HTTPException(400, str(error)) from None
        return {'ok': True}

    @app.post('/calendar/sync')
    def calendar_sync(db: Session = Depends(session)):
        real_calendar_only()
        if not vault.get(gcal.TOKEN_REF):
            raise HTTPException(409, 'Conecte primeiro a conta do Google.')
        result = gcal.sync(engine, vault)
        if result.get('error'):
            raise HTTPException(502, result['error'])
        return {**result, **gcal.status(db, vault)}

    @app.delete('/calendar', status_code=204)
    def calendar_disconnect():
        real_calendar_only()
        gcal.disconnect(engine, vault)

    # ---- Pasta de arquivos ------------------------------------------------

    def storage_out(db: Session):
        target, source = files_dir(db)
        ready = bool(target and target.is_dir())
        return {'files_dir': str(target) if target else None, 'source': source, 'ready': ready,
                'in_onedrive': bool(target and storage.in_onedrive(target)),
                'last_backup': storage.last_backup(target) if ready else None, 'suggestion': storage.suggestion()}

    @app.get('/storage')
    def get_storage(db: Session = Depends(session)):
        return storage_out(db)

    @app.put('/storage')
    def set_storage(payload: StorageInput, db: Session = Depends(session)):
        try:
            target = storage.prepare(payload.files_dir)
        except storage.StorageError as error:
            raise HTTPException(400, str(error)) from None
        db.merge(Setting(key='files_dir', value=str(target)))
        db.commit()
        return storage_out(db)

    def ready_dir(db: Session) -> Path:
        target, _ = files_dir(db)
        if not target:
            raise HTTPException(409, 'Escolha primeiro a pasta de arquivos nas Configurações.')
        try:
            return storage.prepare(str(target))
        except storage.StorageError as error:
            raise HTTPException(400, str(error)) from None

    @app.post('/storage/backup')
    def backup_now(db: Session = Depends(session)):
        if demo:
            raise HTTPException(409, 'O modo de demonstração não gera backups.')
        try:
            return {'file': str(storage.backup(database, ready_dir(db)))}
        except storage.StorageError as error:
            raise HTTPException(400, str(error)) from None

    # ---- Projetos conectados e base de conhecimento ---------------------

    @app.get('/connected')
    def connected_overview(db: Session = Depends(session)):
        target, _ = files_dir(db)
        return connected.overview(db, vault, target)

    @app.get('/knowledge')
    def knowledge_overview(query: str = '', db: Session = Depends(session)):
        target, _ = files_dir(db)
        return knowledge.overview(db, target, query[:200])

    @app.post('/knowledge/structure')
    def knowledge_structure(db: Session = Depends(session)):
        if demo:
            raise HTTPException(409, 'A base de conhecimento real fica indisponível na demonstração.')
        target = ready_dir(db)
        try:
            result = knowledge.ensure_structure(target)
        except knowledge.KnowledgeError as error:
            raise HTTPException(400, str(error)) from None
        return {**result, **knowledge.overview(db, target)}

    class KnowledgeProfileInput(BaseModel):
        profile: str = Field(default='', max_length=4000)

    @app.put('/knowledge/{front_id}/profile')
    def knowledge_profile(front_id: int, payload: KnowledgeProfileInput,
                          db: Session = Depends(session)):
        try:
            saved = knowledge.save_profile(db, front_id, payload.profile)
        except knowledge.KnowledgeError as error:
            raise HTTPException(404, str(error)) from None
        target, _ = files_dir(db)
        index = knowledge.index_project(target, front_id)
        return {'front_id': front_id, 'profile': saved,
                'generated_profile': knowledge.generated_profile(index)}

    @app.post('/storage/export-demands')
    def export_demands(db: Session = Depends(session)):
        rows = [item.model_dump() for item in db.exec(select(Demand).order_by(Demand.id)).all()]
        try:
            return {'file': str(storage.export_demands(rows, ready_dir(db)))}
        except storage.StorageError as error:
            raise HTTPException(400, str(error)) from None

    return app


def parent_closed_by_polling(server) -> bool:
    """Espera o processo pai encerrar sem manter uma leitura bloqueada na entrada padrão.

    No Windows, uma leitura síncrona parada em stdin trava qualquer outra operação nesse mesmo canal, e as bibliotecas
    nativas do motor de voz (carregadas depois) ficavam presas. Aqui o pipe é só consultado: quando o pai fecha a ponta
    de escrita, a consulta falha com ERROR_BROKEN_PIPE. Devolve False quando não for possível consultar (outro sistema
    ou entrada que não é pipe); nesse caso o chamador usa a leitura bloqueante de sempre.
    """
    if os.name != 'nt':
        return False
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.PeekNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD]
    try:
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdin.fileno()))
    except (OSError, ValueError):
        return False
    available = wintypes.DWORD()
    while not server.should_exit:
        if not kernel.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None):
            return ctypes.get_last_error() == 109  # ERROR_BROKEN_PIPE: o pai encerrou
        time.sleep(0.5)
    return True


def run():
    token = secrets.token_urlsafe(32)
    app = create_app(token=token, default_files_dir=storage.installer_choice(), workers=True)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    # O handshake vai só para o pipe do processo pai, nunca para um arquivo de log.
    print(json.dumps({'port': sock.getsockname()[1], 'token': token}), flush=True)
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False))
    if os.getenv('MONITOR_PARENT_PIPE') == '1':
        def watch_parent():
            try:
                if not parent_closed_by_polling(server):
                    sys.stdin.buffer.read()
            finally:
                server.should_exit = True
        threading.Thread(target=watch_parent, daemon=True).start()
    server.run(sockets=[sock])


if __name__ == '__main__':
    run()
