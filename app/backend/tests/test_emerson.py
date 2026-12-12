import importlib.util
from datetime import timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from monitor import emerson
from monitor.main import create_app
from monitor.models import Demand, Email, EmailAccount, EmailAnalysis, Reminder, Setting, now
from monitor.secrets_store import MemoryStore

spec = importlib.util.spec_from_file_location(
    'monitor_test_relay_emerson', Path(__file__).resolve().parents[3] / 'relay/main.py')
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)
APP_TOKEN = 'app-' + 'a' * 40
SITE_TOKEN = 'site-' + 'b' * 40
EMERSON_TOKEN = 'emerson-' + 'c' * 40
AUTH = {'Authorization': 'Bearer session'}
APP = {'Authorization': f'Bearer {APP_TOKEN}'}
EMERSON = {'Authorization': f'Bearer {EMERSON_TOKEN}'}
BRIEFING = {
    'briefing_id': 'briefing-2026-12-12-08',
    'title': 'Prioridades da manhã',
    'summary': 'Foco em proposta e consulta.',
    'priorities': [
        {'title': 'Enviar proposta', 'detail': 'Cliente aguarda desde ontem.',
         'area': 'Nextlink', 'urgency': 'alta'},
        {'title': 'Confirmar consulta', 'detail': 'Pré-natal amanhã.',
         'area': 'Pessoal', 'urgency': 'normal'},
    ],
}
SUGGESTION = {
    'suggestion_id': 'sugestao-consulta-01',
    'title': 'Consulta de pré-natal',
    'detail': 'Levar carteirinha e exames.',
    'area': 'pessoal', 'kind': 'compromisso', 'front_id': None,
    'starts_at': '2026-12-17T13:00:00Z', 'ends_at': '2026-12-17T14:00:00Z',
}
SUMMARY = {
    'summary_id': 'email-0001-abcd1234', 'account_label': 'contato@example.org',
    'front_id': 2, 'sender': 'Ana <ana@example.org>', 'subject': 'Orçamento',
    'received_at': '2026-12-12T10:00:00Z', 'qwen_importance': 'importante',
    'qwen_summary': 'Pedido de orçamento com prazo.', 'suggested_action': 'Enviar proposta',
}


def make_relay(tmp_path, with_emerson=True):
    return relay.create_app(tmp_path / 'relay.db', APP_TOKEN, {'1': SITE_TOKEN},
                            EMERSON_TOKEN if with_emerson else '')


def test_relay_emerson_auth_idempotence_and_flow(tmp_path):
    with TestClient(make_relay(tmp_path)) as api:
        # Tokens não se misturam: app não publica, Emerson não lê como app.
        assert api.post('/emerson/briefing', json=BRIEFING, headers=APP).status_code == 401
        assert api.get('/emerson/briefing/latest', headers=EMERSON).status_code == 401
        assert api.get('/emerson/briefing/latest', headers=APP).json() is None
        first = api.post('/emerson/briefing', json=BRIEFING, headers=EMERSON)
        assert first.status_code == 202
        assert api.post('/emerson/briefing', json=BRIEFING, headers=EMERSON).json() == first.json()
        assert api.post('/emerson/briefing', json={**BRIEFING, 'title': 'Outro'},
                        headers=EMERSON).status_code == 409
        latest = api.get('/emerson/briefing/latest', headers=APP).json()
        assert latest['title'] == BRIEFING['title']
        assert latest['priorities'][0]['urgency'] == 'alta'

        question = {'question_id': 'pergunta-0001', 'text': 'O que priorizo amanhã?'}
        assert api.post('/emerson/questions', json=question, headers=EMERSON).status_code == 401
        asked = api.post('/emerson/questions', json=question, headers=APP)
        assert asked.status_code == 202 and asked.json()['answer'] is None
        assert api.post('/emerson/questions', json=question, headers=APP).json()['id'] == asked.json()['id']
        pending = api.get('/emerson/questions/pending', headers=EMERSON).json()
        assert [q['question_id'] for q in pending] == ['pergunta-0001']
        answered = api.post('/emerson/questions/pergunta-0001/answer',
                            json={'text': 'A proposta primeiro.'}, headers=EMERSON)
        assert answered.json()['answer'] == 'A proposta primeiro.'
        assert api.post('/emerson/questions/pergunta-0001/answer',
                        json={'text': 'Outra resposta.'}, headers=EMERSON).status_code == 409
        assert api.get('/emerson/questions/pending', headers=EMERSON).json() == []
        listed = api.get('/emerson/questions', headers=APP).json()
        assert listed[0]['answer'] == 'A proposta primeiro.'

        assert api.post('/emerson/suggestions', json=SUGGESTION, headers=APP).status_code == 401
        assert api.post('/emerson/suggestions', json=SUGGESTION, headers=EMERSON).status_code == 202
        assert api.post('/emerson/suggestions', json=SUGGESTION, headers=EMERSON).status_code == 202
        suggestions = api.get('/emerson/suggestions', headers=APP).json()
        assert len(suggestions) == 1 and suggestions[0]['area'] == 'pessoal'

        assert api.post('/emerson/email-summaries', json={'items': [SUMMARY]},
                        headers=EMERSON).status_code == 401
        assert api.post('/emerson/email-summaries', json={'items': [SUMMARY]},
                        headers=APP).json() == {'accepted': 1}
        assert api.post('/emerson/email-summaries', json={'items': [SUMMARY]},
                        headers=APP).json() == {'accepted': 0}
        pending_summaries = api.get('/emerson/email-summaries/pending', headers=EMERSON).json()
        assert pending_summaries[0]['qwen_summary'] == SUMMARY['qwen_summary']
        assert 'body' not in pending_summaries[0]
        review = {'importance': 'acao', 'explanation': 'Prazo curto e cliente ativo.',
                  'area': 'profissional'}
        reviewed = api.post(f"/emerson/email-summaries/{SUMMARY['summary_id']}/review",
                            json=review, headers=EMERSON)
        assert reviewed.json()['review']['importance'] == 'acao'
        reviews = api.get('/emerson/email-reviews', headers=APP).json()
        assert len(reviews) == 1 and reviews[0]['review']['explanation'] == review['explanation']


def test_relay_without_emerson_token_keeps_forms_and_disables_bridge(tmp_path):
    with TestClient(make_relay(tmp_path, with_emerson=False)) as api:
        assert api.get('/health').json() == {'ok': True}
        assert api.post('/emerson/briefing', json=BRIEFING, headers=EMERSON).status_code == 503
        assert api.get('/emerson/briefing/latest', headers=APP).status_code == 503


def transport_for(remote_api):
    def handle(request):
        response = remote_api.request(request.method, request.url.raw_path.decode(),
                                      headers=dict(request.headers), content=request.content)
        return httpx.Response(response.status_code, content=response.content)
    return httpx.MockTransport(handle)


def test_backend_sync_suggestions_questions_and_email_reviews(tmp_path):
    vault = MemoryStore()
    app = create_app(tmp_path / 'local', 'session', False, secret_store=vault)
    remote = make_relay(tmp_path)
    with TestClient(app, headers=AUTH) as api, TestClient(remote) as remote_api:
        # Desligado por padrão: sem URL/token nada é chamado nem quebra.
        panel = api.get('/emerson').json()
        assert panel['configured'] is False and panel['briefing'] is None
        assert panel['cadence_hours'] == 2
        # Sem ponte a pergunta nunca bloqueia: fica na fila local.
        queued = api.post('/emerson/questions', json={'text': 'Oi?'})
        assert queued.status_code == 201
        assert queued.json()['status'] == 'na_fila_local'
        assert not emerson.sync(app.state.engine, vault)
        assert api.get('/emerson').json()['questions'][0]['status'] == 'na_fila_local'

        api.put('/relay', json={'url': 'https://relay.example.org', 'token': APP_TOKEN})
        remote_api.post('/emerson/briefing', json=BRIEFING, headers=EMERSON)
        remote_api.post('/emerson/suggestions', json=SUGGESTION, headers=EMERSON)
        remote_api.post('/emerson/suggestions', json={
            **SUGGESTION, 'suggestion_id': 'sugestao-demanda-02', 'title': 'Enviar proposta',
            'area': 'profissional', 'kind': 'ambos', 'front_id': 2,
            'starts_at': (now() + timedelta(days=1)).isoformat(), 'ends_at': None}, headers=EMERSON)

        # E-mail sinalizado pela Qwen (resumo, sem corpo) aguardando reanálise.
        with Session(app.state.engine) as db:
            account = EmailAccount(front_id=2, address='contato@example.org',
                                   host='imap.example.org', username='u', keyring_ref='test')
            db.add(account)
            db.flush()
            email = Email(account_id=account.id, message_id='m1', sender='Ana <ana@example.org>',
                          subject='Orçamento', body_text='corpo completo que não sai daqui',
                          date=now(), analysis_status='analisado')
            db.add(email)
            db.flush()
            db.add(EmailAnalysis(email_id=email.id, categoria='orcamento', importancia='importante',
                                 motivo='Prazo.', resumo='Pedido de orçamento com prazo.',
                                 acao_sugerida='Enviar proposta', confianca=0.9,
                                 modelo='qwen3.5:4b', provisional=False))
            db.commit()
            email_id = email.id

        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        panel = api.get('/emerson').json()
        assert panel['briefing']['title'] == BRIEFING['title']
        assert panel['next_expected_at'] is not None
        assert len(panel['suggestions']) == 2
        assert all(s['status'] == 'pendente' for s in panel['suggestions'])

        pending = remote_api.get('/emerson/email-summaries/pending', headers=EMERSON).json()
        assert len(pending) == 1
        assert pending[0]['qwen_summary'] == 'Pedido de orçamento com prazo.'
        assert 'corpo completo' not in str(pending)
        remote_api.post(f"/emerson/email-summaries/{pending[0]['summary_id']}/review",
                        json={'importance': 'acao', 'explanation': 'Prazo curto.',
                              'area': 'profissional'}, headers=EMERSON)
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        panel = api.get('/emerson').json()
        assert panel['email_reviews'][0]['email_id'] == email_id
        assert panel['email_reviews'][0]['importance'] == 'acao'

        # Aceitar compromisso pessoal cria lembrete; aceitar ambos cria demanda + lembrete.
        by_title = {s['title']: s for s in panel['suggestions']}
        accepted = api.post(f"/emerson/suggestions/{by_title['Consulta de pré-natal']['id']}/accept").json()
        assert accepted['status'] == 'aceita' and accepted['reminder_id']
        assert api.post(f"/emerson/suggestions/{accepted['id']}/accept").json() == accepted
        accepted2 = api.post(f"/emerson/suggestions/{by_title['Enviar proposta']['id']}/accept").json()
        assert accepted2['demand_id'] and accepted2['reminder_id']
        with Session(app.state.engine) as db:
            assert len(db.exec(select(Reminder)).all()) == 2
            demands = db.exec(select(Demand)).all()
            assert len(demands) == 1 and demands[0].created_by == 'emerson'

        # Pergunta sai na sincronização e a resposta volta para o painel.
        with Session(app.state.engine) as db:
            db.merge(Setting(key='relay:url', value='https://relay.example.org'))
            db.commit()
        question = emerson.router  # noqa: F841 (rota exercitada abaixo via sync direto)
        from monitor.models import EmersonQuestion
        with Session(app.state.engine) as db:
            db.add(EmersonQuestion(question_id='pergunta-local-01', text='O que priorizo?'))
            db.commit()
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        pending_q = remote_api.get('/emerson/questions/pending', headers=EMERSON).json()
        # A pergunta da fila local ('Oi?') também sai ao configurar a ponte.
        assert [q['text'] for q in pending_q] == ['Oi?', 'O que priorizo?']
        assert pending_q[1]['question_id'] == 'pergunta-local-01'
        remote_api.post('/emerson/questions/pergunta-local-01/answer',
                        json={'text': 'A proposta primeiro.'}, headers=EMERSON)
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        panel = api.get('/emerson').json()
        assert panel['questions'][0]['status'] == 'respondida'
        assert panel['questions'][0]['answer'] == 'A proposta primeiro.'

        # Cadência configurável e recusa arquiva sem criar nada.
        assert api.put('/emerson/config', json={'cadence_hours': 4}).json() == {'cadence_hours': 4}
        assert api.get('/emerson').json()['cadence_hours'] == 4
        assert api.put('/emerson/config', json={'cadence_hours': 0}).status_code == 422

        # Relay fora: sync falha sem apagar o briefing local.
        def down(request):
            return httpx.Response(503)
        assert not emerson.sync(app.state.engine, vault, transport=httpx.MockTransport(down))
        panel = api.get('/emerson').json()
        assert panel['briefing']['title'] == BRIEFING['title']
        assert 'Falha' in panel['status']


def test_dismiss_suggestion_creates_nothing(tmp_path):
    vault = MemoryStore()
    app = create_app(tmp_path / 'local', 'session', False, secret_store=vault)
    remote = make_relay(tmp_path)
    with TestClient(app, headers=AUTH) as api, TestClient(remote) as remote_api:
        api.put('/relay', json={'url': 'https://relay.example.org', 'token': APP_TOKEN})
        remote_api.post('/emerson/suggestions', json=SUGGESTION, headers=EMERSON)
        assert emerson.sync(app.state.engine, vault, transport=transport_for(remote_api))
        suggestion = api.get('/emerson').json()['suggestions'][0]
        dismissed = api.post(f"/emerson/suggestions/{suggestion['id']}/dismiss").json()
        assert dismissed['status'] == 'recusada'
        assert api.post(f"/emerson/suggestions/{suggestion['id']}/accept").json()['status'] == 'recusada'
        with Session(app.state.engine) as db:
            assert db.exec(select(Reminder)).all() == []
            assert db.exec(select(Demand)).all() == []
