"""Leitura de volta do Google Agenda (0.14.0-alpha.2).

Compromissos da agenda principal da conta conectada entram na agenda
unificada como itens somente leitura, sem duplicar os eventos que o
próprio Monitor criou. Sem conta ou com erro, a agenda local continua.
"""
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from monitor import gcal
from monitor.main import create_app
from monitor.secrets_store import MemoryStore

HEADERS = {'Authorization': 'Bearer session'}
CLIENT = {'client_id': 'cliente-123.apps.googleusercontent.com', 'client_secret': 'segredo-do-cliente'}
ZONE = ZoneInfo('America/Sao_Paulo')


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


class FakeGoogle:
    """Google simulado com escrita (eventos próprios) e leitura paginada."""

    def __init__(self):
        self.events, self.external, self.requests = {}, [], []
        self.fail_read = False
        self.read_requests = []
        self.calendars = None  # None = só principal; lista = calendarList
        self.secondary = {}  # calendar_id -> eventos externos
        self.calendar_list_status = 200

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path
        if request.url.host == 'oauth2.googleapis.com':
            form = parse_qs(request.content.decode())
            if form['grant_type'] == ['authorization_code']:
                return httpx.Response(200, json={
                    'access_token': 'acesso', 'refresh_token': 'renovacao', 'expires_in': 3600,
                    'scope': 'https://www.googleapis.com/auth/calendar.events email'})
            return httpx.Response(200, json={'access_token': 'acesso', 'expires_in': 3600})
        assert request.headers['Authorization'] == 'Bearer acesso'
        if path.endswith('/userinfo'):
            return httpx.Response(200, json={'email': 'pessoa@example.com'})
        if path.endswith('/calendarList'):
            if self.calendar_list_status != 200:
                return httpx.Response(self.calendar_list_status, json={})
            items = self.calendars if self.calendars is not None else [
                {'id': 'pessoa@example.com', 'summary': 'pessoa@example.com',
                 'primary': True, 'selected': True, 'accessRole': 'owner'}]
            return httpx.Response(200, json={'items': items})
        if request.method == 'GET' and path.endswith('/events'):
            self.read_requests.append(request)
            if self.fail_read:
                raise httpx.ConnectError('sem rede', request=request)
            calendar_id = path.split('/calendars/')[1].split('/')[0]
            from urllib.parse import unquote
            calendar_id = unquote(calendar_id)
            if calendar_id in self.secondary:
                return httpx.Response(200, json={'items': self.secondary[calendar_id]})
            items = list(self.events.values()) + self.external
            params = parse_qs(request.url.query.decode())
            if params.get('pageToken') == ['pagina-2']:
                return httpx.Response(200, json={'items': items[2:]})
            return httpx.Response(200, json={'items': items[:2], 'nextPageToken': 'pagina-2'})
        identifier = path.rsplit('/', 1)[-1]
        if request.method == 'POST':
            body = json.loads(request.content)
            if body['id'] in self.events:
                return httpx.Response(409, json={})
            self.events[body['id']] = {**body, 'status': 'confirmed'}
            return httpx.Response(200, json=body)
        if identifier not in self.events:
            return httpx.Response(404, json={})
        if request.method == 'PUT':
            self.events[identifier] = {**json.loads(request.content), 'status': 'confirmed'}
            return httpx.Response(200, json={})
        del self.events[identifier]
        return httpx.Response(204)


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(gcal, 'TRANSPORT', httpx.MockTransport(fake))
    gcal._access.clear()
    gcal._read_cache.clear()
    yield fake
    gcal._access.clear()
    gcal._read_cache.clear()


def connect(api):
    opened = []
    api.app.state.open_browser = opened.append
    assert api.put('/calendar/client', json=CLIENT).status_code == 200
    assert api.post('/calendar/connect').status_code == 200
    query = parse_qs(urlparse(opened[0]).query)
    with httpx.Client(trust_env=False) as browser:
        page = browser.get(query['redirect_uri'][0],
                           params={'state': query['state'][0], 'code': 'codigo'})
    assert 'Agenda conectada' in page.text


def settle(api):
    for _ in range(200):
        if gcal._lock.acquire(blocking=False):
            gcal._lock.release()
            result = api.post('/calendar/sync').json()
            if result['created'] + result['updated'] + result['removed'] == 0:
                return
        time.sleep(0.02)
    raise AssertionError('a sincronização não terminou')


def test_google_commitments_appear_read_only_without_duplicating_own_events(tmp_path, google):
    with TestClient(create_app(tmp_path, 'session', False, secret_store=MemoryStore()),
                    headers=HEADERS) as api:
        connect(api)
        due = (datetime.now(ZONE) + timedelta(days=3)).date()
        api.post('/demands', json={'title': 'Proposta da Ana', 'front_id': 2, 'due': due.isoformat()})
        settle(api)
        assert len(google.events) == 1
        own_id = next(iter(google.events))

        now = datetime.now(timezone.utc)
        today_sp = datetime.now(ZONE).date()
        google.external = [
            {'id': 'ext-consulta', 'status': 'confirmed', 'summary': 'Consulta no Google',
             'location': 'Clínica Exemplo', 'description': 'Levar exames',
             'htmlLink': 'https://calendar.google.com/event?eid=ext-consulta',
             'start': {'dateTime': iso(now + timedelta(days=1, hours=2))},
             'end': {'dateTime': iso(now + timedelta(days=1, hours=3))}},
            {'id': 'ext-aniversario', 'status': 'confirmed', 'summary': 'Aniversário (dia todo)',
             'start': {'date': (today_sp + timedelta(days=2)).isoformat()},
             'end': {'date': (today_sp + timedelta(days=3)).isoformat()}},
            {'id': 'ext-cancelado', 'status': 'cancelled', 'summary': 'Cancelado',
             'start': {'dateTime': iso(now + timedelta(days=1))},
             'end': {'dateTime': iso(now + timedelta(days=1, hours=1))}},
            # Marcações do Monitor escondem mesmo com id desconhecido (ex.: lembrete).
            {'id': 'ext-lembrete-monitor', 'status': 'confirmed', 'summary': 'Lembrete do Monitor',
             'extendedProperties': {'private': {'monitor_reminder': '7'}},
             'start': {'dateTime': iso(now + timedelta(days=1))},
             'end': {'dateTime': iso(now + timedelta(days=1, hours=1))}},
            # Instância de recorrente cujo pai é evento próprio também não duplica.
            {'id': f'{own_id}_20261220T120000Z', 'recurringEventId': own_id,
             'status': 'confirmed', 'summary': 'Proposta da Ana · Nextlink',
             'start': {'date': due.isoformat()}, 'end': {'date': (due + timedelta(days=1)).isoformat()}},
        ]

        listing = api.get('/agenda/events').json()
        titles = [e['title'] for e in listing['events']]
        assert titles.count('Proposta da Ana') == 1  # demanda local, sem cópia do Google
        assert 'Consulta no Google' in titles and 'Aniversário (dia todo)' in titles
        assert 'Cancelado' not in titles and 'Lembrete do Monitor' not in titles

        consulta = next(e for e in listing['events'] if e['title'] == 'Consulta no Google')
        assert consulta['source'] == 'google' and consulta['read_only'] is True
        assert consulta['ref'] == 'google:ext-consulta'
        assert consulta['location'] == 'Clínica Exemplo' and consulta['front_id'] is None
        aniversario = next(e for e in listing['events'] if e['title'].startswith('Aniversário'))
        assert aniversario['all_day'] is True
        assert listing['google']['connected'] is True
        assert listing['google']['email'] == 'pessoa@example.com'
        assert listing['google']['error'] == ''
        assert listing['google']['count'] == 2
        assert listing['google']['diagnosis'] == 'ok'
        assert listing['google']['window_start'] and listing['google']['window_end']

        # Janela padrão 31 dias atrás a 90 à frente, singleEvents ordenado, fuso local.
        assert len(google.read_requests) == 2  # paginação seguida até o fim
        params = parse_qs(google.read_requests[0].url.query.decode())
        assert params['singleEvents'] == ['true'] and params['orderBy'] == ['startTime']
        assert params['timeZone'] == ['America/Sao_Paulo']
        time_min = datetime.fromisoformat(params['timeMin'][0].replace('Z', '+00:00'))
        time_max = datetime.fromisoformat(params['timeMax'][0].replace('Z', '+00:00'))
        assert timedelta(days=30, hours=23) < now - time_min < timedelta(days=31, hours=1)
        assert timedelta(days=89, hours=23) < time_max - now < timedelta(days=90, hours=1)

        # Cache curto: segunda leitura da mesma janela não chama o Google de novo.
        api.get('/agenda/events')
        assert len(google.read_requests) == 2

        status = api.get('/calendar').json()
        assert status['read_events'] == 2 and status['read_error'] == '' and status['read_last_sync']

        # Somente leitura de verdade: nenhuma mutação pelo ref do Google.
        for method, path in [('PUT', '/agenda/events/google:ext-consulta'),
                             ('DELETE', '/agenda/events/google:ext-consulta'),
                             ('POST', '/agenda/events/google:ext-consulta/complete'),
                             ('POST', '/agenda/events/google:ext-consulta/duplicate')]:
            response = api.request(method, path, json={'title': 'Tentativa'})
            assert response.status_code == 409, (method, path)
            assert 'somente leitura' in response.json()['detail']


def test_without_account_local_agenda_works_and_google_state_is_quiet(tmp_path, google):
    with TestClient(create_app(tmp_path, 'session', False, secret_store=MemoryStore()),
                    headers=HEADERS) as api:
        start = datetime.now(timezone.utc) + timedelta(days=1)
        created = api.post('/agenda/events', json={
            'title': 'Compromisso local', 'starts_at': iso(start),
            'ends_at': iso(start + timedelta(hours=1)), 'front_id': 101})
        assert created.status_code == 201
        listing = api.get('/agenda/events').json()
        assert [e['title'] for e in listing['events']] == ['Compromisso local']
        assert listing['google']['connected'] is False and listing['google']['error'] == ''
        assert google.read_requests == []


def test_read_error_keeps_local_events_and_reports_state(tmp_path, google):
    with TestClient(create_app(tmp_path, 'session', False, secret_store=MemoryStore()),
                    headers=HEADERS) as api:
        connect(api)
        start = datetime.now(timezone.utc) + timedelta(days=1)
        api.post('/agenda/events', json={
            'title': 'Compromisso local', 'starts_at': iso(start),
            'ends_at': iso(start + timedelta(hours=1))})
        google.external = [{'id': 'ext-1', 'status': 'confirmed', 'summary': 'Do Google',
                            'start': {'dateTime': iso(start)},
                            'end': {'dateTime': iso(start + timedelta(hours=1))}}]
        google.fail_read = True
        listing = api.get('/agenda/events').json()
        assert [e['title'] for e in listing['events']] == ['Compromisso local']
        assert listing['google']['connected'] is True
        assert 'Sem conexão com o Google Agenda' in listing['google']['error']
        assert 'Sem conexão' in api.get('/calendar').json()['read_error']

        google.fail_read = False  # erro não fica em cache: próxima leitura tenta de novo
        listing = api.get('/agenda/events').json()
        assert 'Do Google' in [e['title'] for e in listing['events']]
        assert listing['google']['error'] == ''


def test_map_event_handles_naive_datetime_and_all_day_end():
    zone = ZONE
    timed = gcal.map_event({'id': 'a', 'summary': 'Sem fuso',
                            'start': {'dateTime': '2026-12-20T10:00:00'},
                            'end': {'dateTime': '2026-12-20T11:00:00'}}, zone)
    assert timed['starts_at'] == datetime(2026, 12, 20, 13, 0, tzinfo=timezone.utc)
    assert timed['all_day'] is False
    all_day = gcal.map_event({'id': 'b', 'summary': 'Dia todo',
                              'start': {'date': '2026-12-20'}, 'end': {'date': '2026-12-21'}}, zone)
    assert all_day['all_day'] is True
    assert all_day['ends_at'] - all_day['starts_at'] == timedelta(days=1)
    assert gcal.map_event({'id': 'c', 'start': {}}, zone) is None
    assert gcal.map_event({'id': 'd', 'start': {'dateTime': 'lixo'}}, zone) is None


def test_reads_selected_secondary_calendars_with_dedupe_and_counts(tmp_path, google):
    """Exame fora da principal aparece, com agenda de origem e contagem."""
    with TestClient(create_app(tmp_path, 'session', False, secret_store=MemoryStore()),
                    headers=HEADERS) as api:
        connect(api)
        now = datetime.now(timezone.utc)
        start = iso(now + timedelta(days=2, hours=3))
        end = iso(now + timedelta(days=2, hours=4))
        google.calendars = [
            {'id': 'pessoa@example.com', 'summary': 'pessoa@example.com',
             'primary': True, 'selected': True, 'accessRole': 'owner'},
            {'id': 'familia@example.com', 'summary': 'Família',
             'selected': True, 'accessRole': 'reader'},
            {'id': 'oculta@example.com', 'summary': 'Não selecionada',
             'selected': False, 'accessRole': 'owner'},
        ]
        google.external = [
            {'id': 'ext-convite', 'iCalUID': 'convite-1', 'status': 'confirmed',
             'summary': 'Ultrassom', 'start': {'dateTime': start},
             'end': {'dateTime': end}}]
        google.secondary = {
            'familia@example.com': [
                # Mesmo convite na agenda da família: não duplica.
                {'id': 'fam-convite', 'iCalUID': 'convite-1', 'status': 'confirmed',
                 'summary': 'Ultrassom', 'start': {'dateTime': start},
                 'end': {'dateTime': end}},
                {'id': 'fam-exame', 'iCalUID': 'exame-1', 'status': 'confirmed',
                 'summary': 'Exame de sangue',
                 'start': {'dateTime': iso(now + timedelta(days=3))},
                 'end': {'dateTime': iso(now + timedelta(days=3, hours=1))}},
            ],
            'oculta@example.com': [
                {'id': 'oculto', 'status': 'confirmed', 'summary': 'Oculto',
                 'start': {'dateTime': start}, 'end': {'dateTime': end}}],
        }
        listing = api.get('/agenda/events').json()
        titles = [e['title'] for e in listing['events']]
        assert titles.count('Ultrassom') == 1
        assert 'Exame de sangue' in titles and 'Oculto' not in titles
        exame = next(e for e in listing['events'] if e['title'] == 'Exame de sangue')
        assert exame['calendar_name'] == 'Família'
        assert exame['calendar_primary'] is False and exame['read_only'] is True
        calendars = {c['name']: c['count'] for c in listing['google']['calendars']}
        assert calendars == {'pessoa@example.com': 1, 'Família': 1}
        status = api.get('/calendar').json()
        assert {c['name']: c['count'] for c in status['read_calendars']} == calendars


def test_old_scope_without_calendar_list_falls_back_to_primary(tmp_path, google):
    with TestClient(create_app(tmp_path, 'session', False, secret_store=MemoryStore()),
                    headers=HEADERS) as api:
        connect(api)
        google.calendar_list_status = 403
        listing = api.get('/agenda/events').json()
        assert listing['google']['connected'] is True
        assert 'reconecte a conta' in listing['google']['calendars_error']
        assert listing['google']['calendars'][0]['primary'] is True
