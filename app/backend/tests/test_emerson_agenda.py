"""Release 0.14: fila local, agenda unificada, cards de ação, ações e feedback."""
import importlib.util
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from monitor import emerson
from monitor.main import create_app
from monitor.models import (AgendaEvent, Demand, EmersonQuestion, EmersonSuggestion,
                            Reminder, now)
from monitor.secrets_store import MemoryStore

spec = importlib.util.spec_from_file_location(
    'monitor_test_relay_agenda', Path(__file__).resolve().parents[3] / 'relay/main.py')
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)
APP_TOKEN = 'app-' + 'a' * 40
SITE_TOKEN = 'site-' + 'b' * 40
EMERSON_TOKEN = 'emerson-' + 'c' * 40
AUTH = {'Authorization': 'Bearer session'}
APP = {'Authorization': f'Bearer {APP_TOKEN}'}
EMERSON = {'Authorization': f'Bearer {EMERSON_TOKEN}'}


def make(tmp_path):
    vault = MemoryStore()
    app = create_app(tmp_path / 'local', 'session', False, secret_store=vault)
    remote = relay.create_app(tmp_path / 'relay.db', APP_TOKEN, {'1': SITE_TOKEN}, EMERSON_TOKEN)
    return vault, app, remote


def transport_for(remote_api):
    def handle(request):
        response = remote_api.request(request.method, request.url.raw_path.decode(),
                                      headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, content=response.content)
    return httpx.MockTransport(handle)


def configure(api):
    api.put('/relay', json={'url': 'https://relay.example.org', 'token': APP_TOKEN})


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


# (a) fila local -----------------------------------------------------------

def test_question_without_bridge_queues_and_sync_sends_after_config(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api, TestClient(remote) as remote_api:
        asked = api.post('/emerson/questions',
                         json={'text': 'Priorizo o quê?', 'context': {'origem': 'teste'}})
        assert asked.status_code == 201
        body = asked.json()
        assert body['status'] == 'na_fila_local'
        assert body['context'] == {'origem': 'teste'}
        assert body['answer_actions'] == []
        panel = api.get('/emerson').json()
        assert panel['configured'] is False and panel['queued_questions'] == 1
        # Sync sem configuração não perde nem envia nada.
        assert not emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        assert remote_api.get('/emerson/questions/pending', headers=EMERSON).json() == []
        # Ao configurar, o sync envia a fila (idempotente por question_id).
        configure(api)
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        pending = remote_api.get('/emerson/questions/pending', headers=EMERSON).json()
        assert [q['question_id'] for q in pending] == [body['question_id']]
        assert pending[0]['context'] == {'origem': 'teste'}
        assert api.get('/emerson').json()['questions'][0]['status'] == 'aguardando_resposta'
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        assert len(remote_api.get('/emerson/questions', headers=APP).json()) == 1


# (b) agenda unificada -----------------------------------------------------

def test_agenda_event_crud_and_unified_refs(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api:
        start = now() + timedelta(days=1)
        created = api.post('/agenda/events', json={
            'title': 'Consulta de pré-natal', 'starts_at': iso(start),
            'ends_at': iso(start + timedelta(hours=1)), 'front_id': 102,
            'location': 'Clínica Exemplo', 'description': 'Levar exames',
            'reminder_minutes': 60})
        assert created.status_code == 201
        event = created.json()
        assert event['ref'] == f"event:{event['id']}" and event['front_id'] == 102

        with Session(app.state.engine) as db:
            demand = Demand(title='Enviar proposta', front_id=2, due=date.today() + timedelta(days=1))
            db.add(demand)
            db.flush()
            # Lembrete ligado à demanda no dia do prazo: demanda não duplica.
            db.add(Reminder(text='Cobrar proposta', when=start, demand_id=demand.id))
            db.add(Reminder(text='Ligar para Ana', when=start + timedelta(hours=2)))
            db.commit()
            demand_id = demand.id

        listing = api.get('/agenda/events', params={
            'start': iso(now() - timedelta(days=1)), 'end': iso(now() + timedelta(days=7))}).json()
        refs = [e['ref'] for e in listing['events']]
        assert event['ref'] in refs
        assert f'demand:{demand_id}' not in refs  # escondida pelo lembrete do mesmo dia
        reminder_ref = next(e['ref'] for e in listing['events'] if e['title'] == 'Cobrar proposta')
        assert next(e for e in listing['events'] if e['ref'] == reminder_ref)['demand_id'] == demand_id
        assert listing['settings']['personal_fronts'][0] == {
            'id': 101, 'name': 'Família', 'color': '#0d213a'}
        assert listing['settings']['view'] == 'mes'

        # Editar na origem certa: evento, lembrete e demanda.
        edited = api.put(f"/agenda/events/{event['ref']}",
                         json={'title': 'Consulta remarcada', 'location': 'Outra clínica'}).json()
        assert edited['title'] == 'Consulta remarcada' and edited['location'] == 'Outra clínica'
        edited_r = api.put(f'/agenda/events/{reminder_ref}',
                           json={'title': 'Cobrar proposta (urgente)'}).json()
        assert edited_r['title'] == 'Cobrar proposta (urgente)'
        # Demanda sem lembrete no dia aparece como dia inteiro e edita prazo/frente.
        with Session(app.state.engine) as db:
            other = Demand(title='Revisar contrato', front_id=1, due=date.today() + timedelta(days=2))
            db.add(other)
            db.commit()
            other_id = other.id
        listing = api.get('/agenda/events').json()
        demand_entry = next(e for e in listing['events'] if e['ref'] == f'demand:{other_id}')
        assert demand_entry['all_day'] is True and demand_entry['source'] == 'demand'
        moved = api.put(f'/agenda/events/demand:{other_id}', json={
            'title': 'Revisar contrato v2', 'front_id': 3,
            'starts_at': iso(now() + timedelta(days=4))}).json()
        assert moved['title'] == 'Revisar contrato v2' and moved['front_id'] == 3

        # Duplicar e concluir.
        copy = api.post(f"/agenda/events/{event['ref']}/duplicate")
        assert copy.status_code == 201 and copy.json()['title'].endswith('(cópia)')
        done = api.post(f"/agenda/events/{copy.json()['ref']}/complete").json()
        assert done['status'] == 'concluido'
        done_demand = api.post(f'/agenda/events/demand:{other_id}/complete').json()
        assert done_demand['status'] == 'concluido'
        with Session(app.state.engine) as db:
            kept = db.get(Demand, other_id)  # concluir na agenda não apaga o card
            assert kept is not None and kept.due is None and kept.stage == 'novo'

        # Excluir: evento cancela, demanda só sai da agenda.
        deleted = api.delete(f"/agenda/events/{event['ref']}").json()
        assert deleted['status'] == 'cancelado'
        refs = [e['ref'] for e in api.get('/agenda/events').json()['events']]
        assert event['ref'] not in refs
        assert api.delete('/agenda/events/event:9999').status_code == 404
        assert api.put('/agenda/events/lixo', json={'title': 'x'}).status_code == 404

        # Configurações de UI persistem.
        saved = api.put('/agenda/ui-settings', json={
            'view': 'dia', 'show_weekend': False, 'day_start': 8, 'day_end': 20,
            'default_duration': 45, 'default_front': 101, 'hidden_fronts': [4],
            'personal_fronts': [{'id': 101, 'name': 'Família', 'color': '#0d213a'},
                                {'id': 105, 'name': 'Igreja', 'color': '#334155'}]}).json()
        assert saved['view'] == 'dia' and saved['personal_fronts'][1]['name'] == 'Igreja'
        assert api.get('/agenda/events').json()['settings']['default_front'] == 101
        assert api.put('/agenda/ui-settings', json={'day_start': 22, 'day_end': 8}).status_code == 422
        assert api.put('/agenda/ui-settings', json={
            'personal_fronts': [{'id': 50, 'name': 'X', 'color': '#000000'}]}).status_code == 422


# (f) convite --------------------------------------------------------------

def test_invite_generates_mailto_and_ics_without_sending(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api:
        start = datetime(2026, 12, 17, 13, 0, tzinfo=timezone.utc)  # 10:00 em SP
        event = api.post('/agenda/events', json={
            'title': 'Reunião com cliente', 'starts_at': iso(start),
            'ends_at': iso(start + timedelta(hours=1)), 'front_id': 2,
            'location': 'Escritório, sala 2', 'description': 'Pauta: proposta',
            'reminder_minutes': 30}).json()
        invite = api.get(f"/agenda/events/{event['ref']}/invite").json()
        assert invite['subject'] == 'Convite: Reunião com cliente'
        assert '17 de dezembro de 2026' in invite['body']
        assert 'das 10:00 às 11:00' in invite['body']
        assert 'Escritório, sala 2' in invite['body']
        assert invite['mailto'].startswith('mailto:?subject=Convite%3A')
        assert 'BEGIN:VCALENDAR' in invite['ics']
        assert 'DTSTART:20261217T130000Z' in invite['ics']
        assert 'SUMMARY:Reunião com cliente' in invite['ics']
        assert 'LOCATION:Escritório\\, sala 2' in invite['ics']
        assert 'TRIGGER:-PT30M' in invite['ics']


# (c) aceitar cards por kind ----------------------------------------------

def publish(api, remote_api, vault, app, suggestion):
    assert remote_api.post('/emerson/suggestions', json=suggestion,
                           headers=EMERSON).status_code == 202
    assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
    return next(s for s in api.get('/emerson').json()['suggestions']
                if s['suggestion_id'] == suggestion['suggestion_id'])


def test_accept_each_suggestion_kind_idempotent(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api, TestClient(remote) as remote_api:
        configure(api)
        start = now() + timedelta(days=2)

        compromisso = publish(api, remote_api, vault, app, {
            'suggestion_id': 'card-compromisso-01', 'title': 'Dentista',
            'detail': 'Levar carteirinha', 'area': 'pessoal', 'kind': 'compromisso',
            'front_id': 102, 'starts_at': iso(start), 'ends_at': iso(start + timedelta(hours=1))})
        accepted = api.post(f"/emerson/suggestions/{compromisso['id']}/accept",
                            json={'title': 'Dentista (confirmado)'}).json()
        assert accepted['status'] == 'aceita' and accepted['event_id'] and accepted['reminder_id']
        assert accepted['result']['ref'] == f"event:{accepted['event_id']}"
        assert api.post(f"/emerson/suggestions/{compromisso['id']}/accept").json() == accepted
        # Na agenda unificada aparece uma vez só (lembrete de aviso escondido).
        titles = [e['title'] for e in api.get('/agenda/events').json()['events']]
        assert titles.count('Dentista (confirmado)') == 1

        demanda = publish(api, remote_api, vault, app, {
            'suggestion_id': 'card-demanda-01', 'title': 'Enviar proposta',
            'area': 'profissional', 'kind': 'demanda', 'front_id': 2,
            'starts_at': iso(start)})
        accepted = api.post(f"/emerson/suggestions/{demanda['id']}/accept").json()
        assert accepted['demand_id'] and accepted['result']['kind'] == 'demanda'
        assert api.post(f"/emerson/suggestions/{demanda['id']}/accept").json() == accepted

        tarefa = publish(api, remote_api, vault, app, {
            'suggestion_id': 'card-tarefa-01', 'title': 'Comprar fraldas',
            'area': 'pessoal', 'kind': 'tarefa', 'front_id': 101, 'starts_at': iso(start)})
        accepted = api.post(f"/emerson/suggestions/{tarefa['id']}/accept").json()
        assert accepted['reminder_id'] and accepted['result']['ref'].startswith('reminder:')

        email = publish(api, remote_api, vault, app, {
            'suggestion_id': 'card-email-01', 'title': 'Cobrar retorno',
            'area': 'profissional', 'kind': 'email', 'front_id': 2,
            'email_to': 'ana@example.org', 'email_subject': 'Retorno da proposta',
            'email_body': 'Olá, Ana! Conseguiu ver a proposta?'})
        assert email['draft']['to'] == 'ana@example.org'
        accepted = api.post(f"/emerson/suggestions/{email['id']}/accept").json()
        assert accepted['status'] == 'aceita'
        assert accepted['draft']['mailto'].startswith('mailto:ana%40example.org?subject=')
        assert accepted['result']['draft']['subject'] == 'Retorno da proposta'
        assert api.post(f"/emerson/suggestions/{email['id']}/accept").json() == accepted

        with Session(app.state.engine) as db:
            assert len(db.exec(select(AgendaEvent)).all()) == 1
            assert len([d for d in db.exec(select(Demand)).all() if d.origin_kind != 'agenda']) == 1
            # lembrete do compromisso + tarefa; e-mail não cria nada nem envia
            assert len(db.exec(select(Reminder)).all()) == 2


# (d) ações nas respostas --------------------------------------------------

def test_answer_actions_apply_idempotent(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api, TestClient(remote) as remote_api:
        configure(api)
        start = now() + timedelta(days=3)
        event = api.post('/agenda/events', json={
            'title': 'Reunião antiga', 'starts_at': iso(start),
            'ends_at': iso(start + timedelta(hours=1)), 'front_id': 2}).json()
        question = api.post('/emerson/questions', json={'text': 'Organiza minha semana?'}).json()
        # Pergunta criada com ponte tenta enviar na hora; garante no relay:
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        answered = remote_api.post(
            f"/emerson/questions/{question['question_id']}/answer",
            json={'text': 'Organizei. Aplica aí:',
                  'actions': [
                      {'id': 'acao-1', 'type': 'add_event', 'label': 'Marcar consulta',
                       'title': 'Consulta', 'starts_at': iso(start + timedelta(days=1)),
                       'ends_at': iso(start + timedelta(days=1, hours=1)), 'front_id': 102},
                      {'id': 'acao-2', 'type': 'update_event', 'label': 'Remarcar reunião',
                       'title': 'Reunião remarcada', 'event_ref': event['ref'],
                       'starts_at': iso(start + timedelta(hours=3))},
                      {'id': 'acao-3', 'type': 'create_demand', 'label': 'Criar demanda',
                       'title': 'Ligar para fornecedor', 'front_id': 1},
                      {'id': 'acao-4', 'type': 'create_task', 'label': 'Criar tarefa',
                       'title': 'Separar documentos', 'starts_at': iso(start)}]},
            headers=EMERSON)
        assert answered.status_code == 200
        assert len(answered.json()['actions']) == 4
        # Repetir a mesma resposta é idempotente; mudar, 409.
        assert remote_api.post(f"/emerson/questions/{question['question_id']}/answer",
                               json={'text': 'Outra.'}, headers=EMERSON).status_code == 409

        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        panel_q = api.get('/emerson').json()['questions'][0]
        assert panel_q['status'] == 'respondida'
        assert [a['id'] for a in panel_q['answer_actions']] == ['acao-1', 'acao-2', 'acao-3', 'acao-4']
        assert all(a['applied'] is False for a in panel_q['answer_actions'])

        for action_id in ('acao-1', 'acao-2', 'acao-3', 'acao-4'):
            applied = api.post(
                f"/emerson/questions/{question['question_id']}/actions/{action_id}/apply").json()
            assert applied['applied'] is True and applied['result']['ref']
            again = api.post(
                f"/emerson/questions/{question['question_id']}/actions/{action_id}/apply").json()
            assert again['result'] == applied['result']  # idempotente
        assert api.post(f"/emerson/questions/{question['question_id']}/actions/nope/apply").status_code == 404

        with Session(app.state.engine) as db:
            events = db.exec(select(AgendaEvent)).all()
            assert {e.title for e in events} == {'Reunião remarcada', 'Consulta'}
            assert len([d for d in db.exec(select(Demand)).all() if d.origin_kind != 'agenda']) == 1
            assert len(db.exec(select(Reminder)).all()) == 1
        panel_q = api.get('/emerson').json()['questions'][0]
        assert all(a['applied'] for a in panel_q['answer_actions'])


# (e) feedback pós-compromisso ---------------------------------------------

def test_feedback_card_generated_once_and_reply_becomes_question(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api:
        end = now() - timedelta(minutes=10)
        with Session(app.state.engine) as db:
            db.add(AgendaEvent(title='Consulta com obstetra', starts_at=end - timedelta(minutes=30),
                               ends_at=end, front_id=102, location='Clínica Exemplo'))
            db.add(AgendaEvent(title='Bloco de foco', starts_at=end - timedelta(hours=2),
                               ends_at=end - timedelta(hours=1), front_id=2))
            db.add(AgendaEvent(title='Café rápido', starts_at=end - timedelta(minutes=20),
                               ends_at=end - timedelta(minutes=5), front_id=101))
            db.add(AgendaEvent(title='Reunião futura', starts_at=now() + timedelta(hours=1),
                               ends_at=now() + timedelta(hours=2), front_id=2))
            db.commit()
        panel = api.get('/emerson').json()
        feedback = [s for s in panel['suggestions'] if s['kind'] == 'feedback']
        # Consulta (palavra-chave) + bloco de 60min; café de 15min e futura, não.
        assert {s['title'] for s in feedback} == {
            'Como foi: Consulta com obstetra?', 'Como foi: Bloco de foco?'}
        card = next(s for s in feedback if 'obstetra' in s['title'])
        assert 'Clínica Exemplo' in card['context']
        # Gerar de novo (sync/painel) nunca duplica.
        assert not emerson.sync(app.state.engine, vault)
        panel = api.get('/emerson').json()
        assert len([s for s in panel['suggestions'] if s['kind'] == 'feedback']) == 2

        replied = api.post(f"/emerson/suggestions/{card['id']}/feedback",
                           json={'text': 'Foi ótimo, próximo exame em 15 dias.'})
        assert replied.status_code == 201
        body = replied.json()
        assert body['suggestion']['status'] == 'aceita'
        assert body['question']['status'] == 'na_fila_local'  # sem ponte, entra na fila
        assert 'próximo exame' in body['question']['text']
        assert 'Consulta com obstetra' in body['question']['context']
        again = api.post(f"/emerson/suggestions/{card['id']}/feedback",
                         json={'text': 'De novo.'}).json()
        assert again['question']['question_id'] == body['question']['question_id']
        with Session(app.state.engine) as db:
            assert len(db.exec(select(EmersonQuestion)).all()) == 1
            assert len(db.exec(select(EmersonSuggestion).where(
                EmersonSuggestion.kind == 'feedback')).all()) == 2


def test_relay_accepts_expanded_kinds_and_personal_fronts(tmp_path):
    vault, app, remote = make(tmp_path)
    with TestClient(remote) as remote_api:
        for kind in ('tarefa', 'email', 'feedback'):
            response = remote_api.post('/emerson/suggestions', json={
                'suggestion_id': f'card-{kind}-relay', 'title': f'Card {kind}',
                'kind': kind, 'front_id': 103, 'email_to': 'a@example.org',
                'context': 'contexto'}, headers=EMERSON)
            assert response.status_code == 202
        assert remote_api.post('/emerson/suggestions', json={
            'suggestion_id': 'card-invalido-01', 'title': 'X', 'kind': 'outro'},
            headers=EMERSON).status_code == 422
        assert remote_api.post('/emerson/suggestions', json={
            'suggestion_id': 'card-invalido-02', 'title': 'X', 'front_id': 50},
            headers=EMERSON).status_code == 422
        listed = remote_api.get('/emerson/suggestions', headers=APP).json()
        assert {s['kind'] for s in listed} == {'tarefa', 'email', 'feedback'}


def test_migration_v14_upgrades_existing_database(tmp_path):
    """Banco da 0.13 (sem colunas novas) abre e ganha agenda/fila local."""
    import sqlite3

    from sqlalchemy import create_engine, text as sql_text

    from monitor.main import migrate

    database = tmp_path / 'monitor.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE emersonquestion (id INTEGER PRIMARY KEY, question_id VARCHAR UNIQUE,'
                   ' text VARCHAR, answer VARCHAR, status VARCHAR, created_at DATETIME, answered_at DATETIME)')
        db.execute("INSERT INTO emersonquestion VALUES (1,'pergunta-antiga','Oi?',NULL,"
                   "'aguardando_envio','2026-12-12 10:00:00',NULL)")
        db.execute('CREATE TABLE emersonsuggestion (id INTEGER PRIMARY KEY, source_key VARCHAR UNIQUE,'
                   ' suggestion_id VARCHAR, title VARCHAR, detail VARCHAR, area VARCHAR, kind VARCHAR,'
                   ' front_id INTEGER, starts_at DATETIME, ends_at DATETIME, status VARCHAR,'
                   ' reminder_id INTEGER, demand_id INTEGER, created_at DATETIME)')
    engine = create_engine(f'sqlite:///{database}')
    migrate(engine)
    migrate(engine)  # idempotente
    with engine.connect() as connection:
        versions = {row[0] for row in connection.execute(sql_text('SELECT version FROM schema_migrations'))}
        assert 14 in versions
        row = connection.execute(sql_text(
            'SELECT context, answer_actions FROM emersonquestion WHERE id=1')).fetchone()
        assert row == ('', '[]')
        tables = {row[0] for row in connection.execute(sql_text(
            "SELECT name FROM sqlite_master WHERE type='table'"))}
        assert 'agendaevent' in tables


def test_frontend_payload_shapes(tmp_path):
    """Nulls explícitos da tela não quebram edição; apply aceita id numérico."""
    vault, app, remote = make(tmp_path)
    with TestClient(app, headers=AUTH) as api:
        start = now() + timedelta(days=1)
        event = api.post('/agenda/events', json={
            'title': 'Sem frente', 'starts_at': iso(start), 'ends_at': None,
            'all_day': False, 'front_id': None, 'location': '', 'description': '',
            'reminder_minutes': 15}).json()
        assert event['front_id'] is None and event['ends_at']
        edited = api.put(f"/agenda/events/{event['ref']}", json={
            'title': 'Editado', 'starts_at': iso(start), 'ends_at': None,
            'front_id': None, 'reminder_minutes': None}).json()
        assert edited['title'] == 'Editado' and edited['reminder_minutes'] is None
        with Session(app.state.engine) as db:
            question = EmersonQuestion(
                question_id='pergunta-acoes-01', text='Oi?', status='respondida',
                answer='Pronto.', answer_actions='[{"id": "a1", "type": "create_task",'
                ' "label": "Criar tarefa", "title": "Tarefa via id numérico",'
                ' "applied": false, "result": null}]')
            db.add(question)
            db.commit()
            local_id = question.id
        applied = api.post(f'/emerson/questions/{local_id}/actions/a1/apply').json()
        assert applied['result']['ref'].startswith('reminder:')
