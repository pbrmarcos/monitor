"""Agenda: lembretes, configurações e agenda unificada editável.

A agenda unificada (GET /agenda/events) junta quatro origens numa lista só,
cada item com um `ref` estável ('event:1', 'reminder:2', 'demand:3', 'google:<id>'):

- AgendaEvent: compromisso de verdade (frentes de trabalho 1-4 e pessoais >=101);
- Reminder pendente/disparado: tarefa/lembrete com hora;
- Demand com `due`: prazo do Kanban, exibido como dia inteiro (all_day);
- Google Agenda (source='google', read_only): compromissos das agendas selecionadas
  da conta conectada, lidos de volta sem duplicar os eventos do Monitor.
  Editar/excluir/concluir/duplicar um item do Google responde 409: a edição
  continua no Google nesta versão. Sem conta ou com erro de leitura, os itens
  locais seguem na lista e o estado vai em `google` na resposta.

Regras para não duplicar na tela:
1. Lembrete com o mesmo origin_key de um AgendaEvent (ex.: compromisso aceito
   de um card do Emerson cria evento + lembrete de aviso) fica escondido —
   o evento representa o compromisso e o lembrete só notifica.
2. Lembrete ligado a uma demanda no mesmo dia do prazo dela esconde a entrada
   da demanda naquele dia (o lembrete já carrega demand_id). Em dias
   diferentes, os dois aparecem.
3. Demandas ganhas/perdidas não aparecem.

Editar/excluir/concluir/duplicar pelo ref age na origem certa. Excluir ou
concluir uma demanda pela agenda só tira o prazo (due) dela — o card segue
no Kanban; nunca apaga a demanda nem muda a etapa.
"""
import json
from datetime import datetime, time, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlmodel import Session, select
from sqlalchemy import text

from . import gcal, notifications as notification_center, reminders
from .models import AgendaEvent, Demand, Reminder, Notice, Setting, as_utc, now

WEEKDAYS_PT = ('segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira',
               'sexta-feira', 'sábado', 'domingo')
MONTHS_PT = ('janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho',
             'agosto', 'setembro', 'outubro', 'novembro', 'dezembro')

DEFAULT_PERSONAL_FRONTS = [
    {'id': 101, 'name': 'Família', 'color': '#0d213a'},
    {'id': 102, 'name': 'Saúde', 'color': '#0094ec'},
    {'id': 103, 'name': 'Finanças', 'color': '#0e7490'},
    {'id': 104, 'name': 'Casa', 'color': '#64748b'},
]
UI_DEFAULTS = {'view': 'mes', 'show_weekend': True, 'day_start': 7, 'day_end': 21,
               'default_duration': 60, 'default_front': 1, 'hidden_fronts': [],
               'personal_fronts': DEFAULT_PERSONAL_FRONTS}


def valid_front(value):
    return value is None or 1 <= value <= 4 or 101 <= value <= 9999


def agenda_zone(db):
    try:
        return ZoneInfo(reminders.settings(db)['timezone'])
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo('America/Sao_Paulo')


def ui_settings(db):
    result = {**UI_DEFAULTS, 'hidden_fronts': [], 'personal_fronts': [dict(f) for f in DEFAULT_PERSONAL_FRONTS]}
    item = db.get(Setting, 'agenda:ui')
    if item:
        try:
            saved = json.loads(item.value)
            if isinstance(saved, dict):
                result.update({k: v for k, v in saved.items() if k in UI_DEFAULTS})
        except ValueError:
            pass
    result['timezone'] = reminders.settings(db)['timezone']
    return result


def event_out(item):
    return {'ref': f'event:{item.id}', 'source': 'event', 'id': item.id, 'title': item.title,
            'starts_at': as_utc(item.starts_at), 'ends_at': as_utc(item.ends_at),
            'all_day': item.all_day, 'front_id': item.front_id, 'location': item.location,
            'description': item.description, 'status': item.status, 'demand_id': None,
            'reminder_minutes': item.reminder_minutes, 'origin_key': item.origin_key,
            'created_at': as_utc(item.created_at)}


def reminder_out(item, demand=None):
    start = as_utc(item.when)
    return {'ref': f'reminder:{item.id}', 'source': 'reminder', 'id': item.id, 'title': item.text,
            'starts_at': start, 'ends_at': start + timedelta(minutes=30), 'all_day': False,
            'front_id': demand.front_id if demand else None, 'location': '', 'description': '',
            'status': item.status, 'demand_id': item.demand_id, 'reminder_minutes': None,
            'origin_key': item.origin_key, 'created_at': as_utc(item.created_at)}


def demand_out(item, zone):
    start = datetime.combine(item.due, time.min, tzinfo=zone).astimezone(timezone.utc)
    return {'ref': f'demand:{item.id}', 'source': 'demand', 'id': item.id, 'title': item.title,
            'starts_at': start, 'ends_at': start + timedelta(days=1), 'all_day': True,
            'front_id': item.front_id, 'location': '', 'description': item.summary or '',
            'status': 'pendente', 'stage': item.stage, 'demand_id': item.id,
            'reminder_minutes': None, 'origin_key': None, 'created_at': as_utc(item.created_at)}


def unified_events(db, start=None, end=None):
    zone = agenda_zone(db)
    entries = []
    events = db.exec(select(AgendaEvent).where(AgendaEvent.status != 'cancelado')).all()
    event_keys = {e.origin_key for e in events if e.origin_key}
    for item in events:
        entries.append(event_out(item))
    demands = {d.id: d for d in db.exec(select(Demand)).all()}
    hidden_demands = set()
    for item in db.exec(select(Reminder).where(
            Reminder.status.in_(('pendente', 'disparado')))).all():
        demand = demands.get(item.demand_id) if item.demand_id else None
        if demand and demand.due and as_utc(item.when).astimezone(zone).date() == demand.due:
            hidden_demands.add(demand.id)  # regra 2: lembrete representa a demanda no dia
        if item.origin_key and item.origin_key in event_keys:
            continue  # regra 1: evento representa o compromisso
        entries.append(reminder_out(item, demand))
    for item in demands.values():
        if not item.due or item.stage in ('ganho', 'perdido') or item.id in hidden_demands:
            continue
        entries.append(demand_out(item, zone))
    if start is not None:
        entries = [e for e in entries if e['ends_at'] > start]
    if end is not None:
        entries = [e for e in entries if e['starts_at'] < end]
    entries.sort(key=lambda e: (e['starts_at'], not e['all_day'], e['ref']))
    return entries


def parse_ref(ref):
    source, _, identifier = (ref or '').partition(':')
    if source == 'google':
        raise HTTPException(409, 'Compromisso do Google Agenda é somente leitura no Monitor. Edite no Google Agenda.')
    if source not in ('event', 'reminder', 'demand') or not identifier.isdigit():
        raise HTTPException(404, 'Item da agenda não encontrado.')
    return source, int(identifier)


def get_entry(db, ref):
    source, identifier = parse_ref(ref)
    zone = agenda_zone(db)
    if source == 'event':
        item = db.get(AgendaEvent, identifier)
        if item:
            return source, item, event_out(item)
    elif source == 'reminder':
        item = db.get(Reminder, identifier)
        if item:
            demand = db.get(Demand, item.demand_id) if item.demand_id else None
            return source, item, reminder_out(item, demand)
    else:
        item = db.get(Demand, identifier)
        if item and item.due:
            return source, item, demand_out(item, zone)
    raise HTTPException(404, 'Item da agenda não encontrado.')


def format_when_pt(entry, zone):
    start = entry['starts_at'].astimezone(zone)
    date_text = (f"{WEEKDAYS_PT[start.weekday()]}, {start.day} de "
                 f"{MONTHS_PT[start.month - 1]} de {start.year}")
    if entry['all_day']:
        return f'{date_text} (dia inteiro)'
    end = entry['ends_at'].astimezone(zone)
    if end.date() == start.date():
        return f"{date_text}, das {start:%H:%M} às {end:%H:%M}"
    return (f"{date_text} às {start:%H:%M} até {WEEKDAYS_PT[end.weekday()]}, "
            f"{end.day} de {MONTHS_PT[end.month - 1]} às {end:%H:%M}")


def _ics_escape(value):
    return (str(value or '').replace('\\', '\\\\').replace(';', '\\;')
            .replace(',', '\\,').replace('\r\n', '\\n').replace('\n', '\\n'))


def invite_out(db, entry):
    """Convite pronto para enviar por e-mail (mailto/.ics). Nunca envia nada."""
    zone = agenda_zone(db)
    subject = f"Convite: {entry['title']}"
    lines = [f"Olá! Quero te convidar para: {entry['title']}", '',
             f"Quando: {format_when_pt(entry, zone)}"]
    if entry['location']:
        lines.append(f"Onde: {entry['location']}")
    if entry['description']:
        lines += ['', entry['description']]
    lines += ['', 'O arquivo .ics em anexo (se você anexar) adiciona na sua agenda.']
    body = '\n'.join(lines)
    start, end = entry['starts_at'], entry['ends_at']
    if entry['all_day']:
        dtstart = f"DTSTART;VALUE=DATE:{start.astimezone(zone):%Y%m%d}"
        dtend = f"DTEND;VALUE=DATE:{end.astimezone(zone):%Y%m%d}"
    else:
        dtstart = f"DTSTART:{start.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"
        dtend = f"DTEND:{end.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"
    ics_lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Monitor//Agenda//PT-BR',
                 'BEGIN:VEVENT', f"UID:{entry['ref'].replace(':', '-')}@monitor.local",
                 f"DTSTAMP:{now():%Y%m%dT%H%M%SZ}", dtstart, dtend,
                 f"SUMMARY:{_ics_escape(entry['title'])}"]
    if entry['location']:
        ics_lines.append(f"LOCATION:{_ics_escape(entry['location'])}")
    if entry['description']:
        ics_lines.append(f"DESCRIPTION:{_ics_escape(entry['description'])}")
    if entry.get('reminder_minutes') is not None:
        ics_lines += ['BEGIN:VALARM', 'ACTION:DISPLAY',
                      f"TRIGGER:-PT{int(entry['reminder_minutes'])}M",
                      f"DESCRIPTION:{_ics_escape(entry['title'])}", 'END:VALARM']
    ics_lines += ['END:VEVENT', 'END:VCALENDAR']
    return {'ref': entry['ref'], 'title': entry['title'], 'subject': subject, 'body': body,
            'ics': '\r\n'.join(ics_lines) + '\r\n',
            'mailto': f"mailto:?subject={quote(subject)}&body={quote(body)}",
            'starts_at': entry['starts_at'], 'ends_at': entry['ends_at'],
            'all_day': entry['all_day'], 'location': entry['location']}


class ReminderInput(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    when: datetime
    demand_id: int | None = Field(default=None, gt=0)

    @field_validator('text')
    @classmethod
    def title(cls, value):
        if not value.strip():
            raise ValueError('Informe o texto do lembrete.')
        return value.strip()

    @field_validator('when')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None:
            raise ValueError('Informe data, hora e fuso horário.')
        return value.astimezone(timezone.utc)


class AgendaSettings(BaseModel):
    summary_enabled: bool = True
    summary_time: str = Field(default='07:30', pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    timezone: str = 'America/Sao_Paulo'
    notifications_enabled: bool = True
    notification_details: bool = False
    auto_email_reminders: bool = False

    @field_validator('timezone')
    @classmethod
    def zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Escolha um fuso horário válido.') from None
        return value


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError('Informe data, hora e fuso horário.')
    return value.astimezone(timezone.utc)


class EventInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    starts_at: datetime
    ends_at: datetime | None = None
    all_day: bool = False
    front_id: int | None = None
    location: str = Field(default='', max_length=300)
    description: str = Field(default='', max_length=4000)
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)

    @field_validator('title')
    @classmethod
    def strip_title(cls, value):
        if not value.strip():
            raise ValueError('Informe o título do compromisso.')
        return value.strip()

    @field_validator('starts_at', 'ends_at')
    @classmethod
    def aware(cls, value):
        return _aware(value)

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not valid_front(value):
            raise ValueError('Frente inválida: use 1-4 (trabalho) ou 101+ (pessoal).')
        return value

    @model_validator(mode='after')
    def interval(self):
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            if self.all_day:
                self.ends_at = self.starts_at + timedelta(days=1)
            else:
                raise ValueError('O fim precisa ser depois do início.')
        return self


class EventPatch(BaseModel):
    """Edição parcial pelo ref; campos que a origem não tem são ignorados."""
    title: str | None = Field(default=None, min_length=1, max_length=300)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    all_day: bool | None = None
    front_id: int | None = None
    location: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    reminder_minutes: int | None = Field(default=None, ge=0, le=10080)
    status: str | None = Field(default=None, pattern=r'^(pendente|concluido|cancelado)$')

    @field_validator('title')
    @classmethod
    def strip_title(cls, value):
        if value is not None and not value.strip():
            raise ValueError('Informe o título.')
        return value.strip() if value else value

    @field_validator('starts_at', 'ends_at')
    @classmethod
    def aware(cls, value):
        return _aware(value)

    @field_validator('front_id')
    @classmethod
    def front(cls, value):
        if not valid_front(value):
            raise ValueError('Frente inválida: use 1-4 (trabalho) ou 101+ (pessoal).')
        return value


class PersonalFront(BaseModel):
    id: int = Field(ge=101, le=9999)
    name: str = Field(min_length=1, max_length=60)
    color: str = Field(default='#64748b', pattern=r'^#[0-9a-fA-F]{6}$')


class UiSettingsInput(BaseModel):
    view: str | None = Field(default=None, pattern=r'^(semana|dia|lista)$')
    show_weekend: bool | None = None
    day_start: int | None = Field(default=None, ge=0, le=23)
    day_end: int | None = Field(default=None, ge=1, le=24)
    default_duration: int | None = Field(default=None, ge=5, le=1440)
    default_front: int | None = None
    hidden_fronts: list[int] | None = Field(default=None, max_length=50)
    personal_fronts: list[PersonalFront] | None = Field(default=None, max_length=20)

    @field_validator('default_front')
    @classmethod
    def front(cls, value):
        if not valid_front(value):
            raise ValueError('Frente inválida: use 1-4 (trabalho) ou 101+ (pessoal).')
        return value

    @field_validator('hidden_fronts')
    @classmethod
    def hidden(cls, value):
        if value is not None and any(not valid_front(v) or v is None for v in value):
            raise ValueError('Frente inválida em hidden_fronts.')
        return value

    @model_validator(mode='after')
    def check(self):
        if self.day_start is not None and self.day_end is not None and self.day_end <= self.day_start:
            raise ValueError('O fim do dia precisa ser depois do início.')
        if self.personal_fronts is not None:
            ids = [f.id for f in self.personal_fronts]
            if len(set(ids)) != len(ids):
                raise ValueError('Frentes pessoais com id repetido.')
        return self


def router(engine, session, demo, vault=None):
    api = APIRouter()

    @api.get('/agenda/settings')
    def config(db: Session = Depends(session)):
        return reminders.settings(db)

    @api.put('/agenda/settings')
    def save_config(payload: AgendaSettings, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        for key, value in payload.model_dump().items():
            db.merge(Setting(key=f'agenda:{key}', value=str(value).lower() if isinstance(value, bool) else value))
        if not payload.notifications_enabled:
            for item in db.exec(select(Notice).where(Notice.desktop_status == 'pendente')).all():
                item.desktop_status = 'silenciada'
                db.add(item)
        db.commit()
        return reminders.settings(db)

    @api.get('/agenda/ui-settings')
    def get_ui_settings(db: Session = Depends(session)):
        return ui_settings(db)

    @api.put('/agenda/ui-settings')
    def save_ui_settings(payload: UiSettingsInput, db: Session = Depends(session)):
        current = ui_settings(db)
        updates = payload.model_dump(exclude_unset=True)
        if 'personal_fronts' in updates and updates['personal_fronts'] is not None:
            updates['personal_fronts'] = [f if isinstance(f, dict) else f
                                          for f in updates['personal_fronts']]
        merged = {**{k: current[k] for k in UI_DEFAULTS},
                  **{k: v for k, v in updates.items() if v is not None}}
        if merged['day_end'] <= merged['day_start']:
            raise HTTPException(422, 'O fim do dia precisa ser depois do início.')
        db.merge(Setting(key='agenda:ui', value=json.dumps(merged, ensure_ascii=False)))
        db.commit()
        return ui_settings(db)

    @api.get('/agenda/events')
    def list_events(start: datetime | None = None, end: datetime | None = None,
                    db: Session = Depends(session)):
        start, end = _aware(start), _aware(end)
        entries = unified_events(db, start, end)
        google = {'connected': False, 'email': '', 'error': '', 'read_only': True,
                  'count': 0, 'configured': False, 'diagnosis': 'nao_conectado',
                  'window_start': start, 'window_end': end, 'last_sync': None,
                  'calendars': [], 'calendars_error': ''}
        if not demo and vault is not None:
            read = gcal.list_events(engine, vault, start, end,
                                    reminders.settings(db)['timezone'])
            google = {'connected': read['connected'], 'email': read['email'],
                      'error': read['error'], 'read_only': True,
                      'count': len(read['events']),
                      'configured': read.get('configured', False),
                      'diagnosis': read.get('diagnosis', ''),
                      'window_start': read.get('window_start'),
                      'window_end': read.get('window_end'),
                      'last_sync': read.get('last_sync'),
                      'calendars': read.get('calendars', []),
                      'calendars_error': read.get('calendars_error', '')}
            entries += [e for e in read['events']
                        if (start is None or e['ends_at'] > start)
                        and (end is None or e['starts_at'] < end)]
            entries.sort(key=lambda e: (e['starts_at'], not e['all_day'], e['ref']))
        if not demo:
            # Compromisso que exige preparo vira demanda explicada
            # (exame/consulta, férias, reserva), sem duplicar.
            from . import prep
            if prep.generate(db, [e for e in entries
                                  if e.get('source') in ('event', 'google')]):
                db.commit()
        return {'events': entries, 'settings': ui_settings(db), 'google': google}

    @api.post('/agenda/events', status_code=201)
    def create_event(payload: EventInput, db: Session = Depends(session)):
        data = payload.model_dump()  # front_id nulo = sem frente (respeita a tela)
        if data['ends_at'] is None:
            data['ends_at'] = data['starts_at'] + (timedelta(days=1) if data['all_day']
                else timedelta(minutes=ui_settings(db)['default_duration']))
        item = AgendaEvent(**data)
        db.add(item)
        db.commit()
        db.refresh(item)
        return event_out(item)

    @api.put('/agenda/events/{ref}')
    def update_event(ref: str, payload: EventPatch, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        source, item, _ = get_entry(db, ref)
        data = payload.model_dump(exclude_unset=True)
        zone = agenda_zone(db)
        if source == 'event':
            for key, value in data.items():
                if value is None and key not in ('front_id', 'reminder_minutes'):
                    continue  # null da tela = não mexer (exceto limpar frente/aviso)
                setattr(item, key, value)
            if as_utc(item.ends_at) <= as_utc(item.starts_at):
                if item.all_day:
                    item.ends_at = as_utc(item.starts_at) + timedelta(days=1)
                else:
                    raise HTTPException(422, 'O fim precisa ser depois do início.')
        elif source == 'reminder':
            if data.get('title'):
                item.text = data['title']
            if data.get('starts_at'):
                item.when = data['starts_at']
            if data.get('status'):
                item.status = 'concluido' if data['status'] == 'concluido' else \
                    'cancelado' if data['status'] == 'cancelado' else 'pendente'
            elif data.get('title') or data.get('starts_at'):
                item.status = 'pendente'
            item.revision += 1
            reminders.withdraw_notices(db, item.id)
        else:  # demand: título, prazo e frente de trabalho
            if data.get('title'):
                item.title = data['title']
            if data.get('starts_at'):
                item.due = data['starts_at'].astimezone(zone).date()
            if data.get('front_id') and 1 <= data['front_id'] <= 4:
                item.front_id = data['front_id']
            if data.get('description') is not None:
                item.summary = data['description'][:6000]
        db.add(item)
        db.commit()
        db.refresh(item)
        return get_entry(db, ref)[2] if not (source == 'demand' and not item.due) else \
            {'ref': ref, 'source': source, 'id': item.id, 'status': 'removido_da_agenda'}

    @api.delete('/agenda/events/{ref}')
    def delete_event(ref: str, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        source, item, entry = get_entry(db, ref)
        if source == 'event':
            item.status = 'cancelado'
            status = 'cancelado'
        elif source == 'reminder':
            item.status = 'cancelado'
            reminders.withdraw_notices(db, item.id)
            status = 'cancelado'
        else:  # demanda: só sai da agenda, o card continua no Kanban
            item.due = None
            status = 'removido_da_agenda'
        db.add(item)
        db.commit()
        return {'ok': True, 'ref': ref, 'source': source, 'id': item.id, 'status': status}

    @api.post('/agenda/events/{ref}/duplicate', status_code=201)
    def duplicate_event(ref: str, db: Session = Depends(session)):
        source, item, entry = get_entry(db, ref)
        if source == 'event':
            copy = AgendaEvent(title=f'{item.title} (cópia)'[:300], starts_at=item.starts_at,
                               ends_at=item.ends_at, all_day=item.all_day, front_id=item.front_id,
                               location=item.location, description=item.description,
                               reminder_minutes=item.reminder_minutes)
            db.add(copy)
            db.commit()
            db.refresh(copy)
            return event_out(copy)
        if source == 'reminder':
            copy = Reminder(text=f'{item.text} (cópia)'[:300], when=item.when,
                            demand_id=item.demand_id)
            db.add(copy)
            db.commit()
            db.refresh(copy)
            demand = db.get(Demand, copy.demand_id) if copy.demand_id else None
            return reminder_out(copy, demand)
        copy = Demand(title=f'{item.title} (cópia)'[:300], front_id=item.front_id,
                      contact=item.contact, channel=item.channel, stage=item.stage,
                      priority=item.priority, due=item.due, summary=item.summary,
                      created_by=item.created_by)
        db.add(copy)
        db.commit()
        db.refresh(copy)
        return demand_out(copy, agenda_zone(db))

    @api.post('/agenda/events/{ref}/complete')
    def complete_event(ref: str, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        source, item, entry = get_entry(db, ref)
        if source == 'demand':  # conclui na agenda: tira o prazo, mantém o card
            item.due = None
            db.add(item)
            db.commit()
            return {'ok': True, 'ref': ref, 'source': source, 'id': item.id,
                    'status': 'concluido', 'title': entry['title']}
        item.status = 'concluido'
        if source == 'reminder':
            reminders.withdraw_notices(db, item.id)
        db.add(item)
        db.commit()
        db.refresh(item)
        return get_entry(db, ref)[2]

    @api.get('/agenda/events/{ref}/invite')
    def event_invite(ref: str, db: Session = Depends(session)):
        return invite_out(db, get_entry(db, ref)[2])

    @api.get('/reminders')
    def list_reminders(db: Session = Depends(session)):
        return [reminders.output(item) for item in db.exec(select(Reminder).order_by(Reminder.when)).all()]

    def validate_demand(payload, db):
        if payload.demand_id and not db.get(Demand, payload.demand_id):
            raise HTTPException(404, 'Demanda não encontrada.')

    @api.post('/reminders', status_code=201)
    def create(payload: ReminderInput, db: Session = Depends(session)):
        validate_demand(payload, db)
        item = Reminder(**payload.model_dump())
        db.add(item)
        db.commit()
        db.refresh(item)
        return reminders.output(item)

    def get(identifier, db):
        item = db.get(Reminder, identifier)
        if not item:
            raise HTTPException(404, 'Lembrete não encontrado.')
        return item

    @api.put('/reminders/{identifier}')
    def update(identifier: int, payload: ReminderInput, db: Session = Depends(session)):
        db.execute(text('BEGIN IMMEDIATE'))
        validate_demand(payload, db)
        item = get(identifier, db)
        reminders.withdraw_notices(db, identifier)
        for key, value in payload.model_dump().items():
            setattr(item, key, value)
        item.status = 'pendente'
        item.revision += 1
        db.add(item)
        db.commit()
        db.refresh(item)
        return reminders.output(item)

    @api.post('/reminders/{identifier}/{action}')
    def resolve(identifier: int, action: str, db: Session = Depends(session)):
        if action not in ('complete', 'cancel'):
            raise HTTPException(404, 'Ação não encontrada.')
        db.execute(text('BEGIN IMMEDIATE'))
        item = get(identifier, db)
        item.status = 'concluido' if action == 'complete' else 'cancelado'
        reminders.withdraw_notices(db, identifier)
        db.add(item)
        db.commit()
        db.refresh(item)
        return reminders.output(item)

    @api.get('/agenda/summary')
    def summary(db: Session = Depends(session)):
        return reminders.summary(db, now())

    @api.get('/agenda/alert')
    def alert(db: Session = Depends(session)):
        unread = db.exec(select(Notice).where(
            Notice.read == False, Notice.dismissed_at == None)).all()
        return {'active': bool(unread), 'unread': len(unread),
                'critical': sum(n.severity == 'critica' for n in unread)}

    @api.get('/notifications')
    def notices(include_dismissed: bool = False, db: Session = Depends(session)):
        # Abrir a central materializa o que o estado local já sabe (sem rede).
        notification_center.generate_local(db, demo=demo)
        db.commit()
        query = select(Notice).order_by(Notice.id.desc()).limit(200)
        items = db.exec(query).all()
        if not include_dismissed:
            items = [n for n in items if n.dismissed_at is None]
        return [notification_center.output(n) for n in items]

    @api.get('/notifications/whatsapp')
    def whatsapp_config(db: Session = Depends(session)):
        return {**notification_center.whatsapp_config(db),
                'bridge_connected': False,
                'state': 'aguardando ponte/WhatsApp conectado — '
                         'nenhum envio ativo'}

    @api.put('/notifications/whatsapp')
    def save_whatsapp_config(payload: dict, db: Session = Depends(session)):
        config = notification_center.save_whatsapp_config(db, payload)
        notification_center.generate_local(db)
        db.commit()
        return config

    @api.get('/notifications/summary')
    def notices_summary(db: Session = Depends(session)):
        notification_center.generate_local(db, demo=demo)
        db.commit()
        unread = db.exec(select(Notice).where(
            Notice.read == False, Notice.dismissed_at == None)).all()
        return {'unread': len(unread),
                'critical': sum(n.severity == 'critica' for n in unread),
                'important': sum(n.severity == 'importante' for n in unread)}

    def get_notice(identifier, db):
        item = db.get(Notice, identifier)
        if not item:
            raise HTTPException(404, 'Notificação não encontrada.')
        return item

    @api.post('/notifications/{identifier}/read', status_code=204)
    def read(identifier: int, db: Session = Depends(session)):
        item = get_notice(identifier, db)
        item.read = True
        if item.desktop_status == 'pendente':
            item.desktop_status = 'silenciada'
        db.add(item)
        db.commit()

    @api.post('/notifications/read-all', status_code=204)
    def read_all(db: Session = Depends(session)):
        for item in db.exec(select(Notice).where(
                Notice.read == False, Notice.dismissed_at == None)).all():
            item.read = True
            if item.desktop_status == 'pendente':
                item.desktop_status = 'silenciada'
            db.add(item)
        db.commit()

    @api.post('/notifications/{identifier}/dismiss', status_code=204)
    def dismiss_notice(identifier: int, db: Session = Depends(session)):
        item = get_notice(identifier, db)
        item.read = True
        item.dismissed_at = now()
        if item.desktop_status == 'pendente':
            item.desktop_status = 'silenciada'
        db.add(item)
        db.commit()

    class UpdateNoticeInput(BaseModel):
        version: str = Field(min_length=1, max_length=40)

    @api.post('/notifications/update-available', status_code=201)
    def update_available(payload: UpdateNoticeInput,
                         db: Session = Depends(session)):
        # Poda: atualização não entra no sino; fica em Configurações.
        return {'created': False}

    @api.get('/notifications/desktop')
    def delivery(db: Session = Depends(session)):
        config = reminders.settings(db)
        if demo or not config['notifications_enabled']:
            return []
        items = db.exec(select(Notice).where(Notice.desktop_status == 'pendente', Notice.read == False, Notice.dismissed_at == None).order_by(Notice.id).limit(5)).all()
        return [{'id': n.id, 'title': n.title, 'body': n.body if config['notification_details'] else 'Abra o Monitor para conferir os detalhes.',
                 'demand_id': n.demand_id} for n in items]

    @api.post('/notifications/{identifier}/delivered', status_code=204)
    def delivered(identifier: int, db: Session = Depends(session)):
        item = db.get(Notice, identifier)
        if item and item.desktop_status == 'pendente':
            item.desktop_status = 'enviada'
            db.add(item)
            db.commit()

    return api
