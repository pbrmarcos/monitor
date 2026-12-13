"""Triagem automática (0.14.0-alpha.3): lido, demanda, decisão e aprendizado."""
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from monitor import triage
from monitor.main import create_app
from monitor.models import (Demand, Email, EmailAccount, EmailAnalysis,
                            Setting, Suggestion, TriageLog, TriageRule)
from monitor.secrets_store import MemoryStore

HEADERS = {'Authorization': 'Bearer teste'}


class FakeConnection:
    """IMAP mínimo: registra STORE de \\Seen, nunca apaga nada."""

    def __init__(self, store):
        self.store = store

    def login(self, username, password):
        self.store.append(('login', username))

    def select(self, folder, readonly=False):
        self.store.append(('select', folder, readonly))
        return 'OK', [b'1']

    def uid(self, command, *args):
        self.store.append((command, args))
        return 'OK', [b'']

    def logout(self):
        return 'BYE', [b'']


@pytest.fixture
def app(tmp_path):
    vault = MemoryStore()
    vault.set('imap:contato@nextlink.example', 'senha')
    store = []
    application = create_app(tmp_path, token='teste', demo=False,
                             secret_store=vault,
                             connector=lambda host, port: FakeConnection(store))
    application.state.fake_imap = store
    with TestClient(application) as client:
        yield application, client


def seed(application, sender='Ana <ana@cliente.example>', subject='Assunto',
         importancia='info', categoria='informativo', criar=False,
         confianca=0.9, provisional=False, bulk=False, uid=10, front=2):
    engine = application.state.engine
    with Session(engine) as db:
        account = db.exec(select(EmailAccount)).first()
        if not account:
            account = EmailAccount(
                front_id=front, address='contato@nextlink.example',
                host='imap.example', username='contato@nextlink.example',
                keyring_ref='imap:contato@nextlink.example', status='ok')
            db.add(account)
            db.flush()
        message = Email(account_id=account.id,
                        message_id=f'<{uid}-{subject}@example>',
                        sender=sender, subject=subject, body_text='corpo',
                        uid=uid, bulk=bulk, analysis_status='analisado')
        db.add(message)
        db.flush()
        db.add(EmailAnalysis(
            email_id=message.id, categoria=categoria, importancia=importancia,
            motivo='motivo', resumo='resumo', acao_sugerida='Responder Ana',
            criar_demanda=criar, confianca=confianca, provisional=provisional))
        db.commit()
        return message.id


def test_info_vira_lido_no_monitor_e_no_imap_com_log_e_desfazer(app):
    application, client = app
    email_id = seed(application)
    counts = triage.run_pending(application.state.engine,
                                application.state.vault,
                                lambda h, p: FakeConnection(application.state.fake_imap))
    assert counts['lido'] == 1 and counts['imap'] == 1
    with Session(application.state.engine) as db:
        message = db.get(Email, email_id)
        assert message.monitor_read and message.imap_seen
        assert message.triage_status == 'lido'
        logs = db.exec(select(TriageLog)).all()
        assert [log.action for log in logs] == ['lido']
        assert logs[0].imap_marked
    assert any(entry[0] == 'STORE' and '+FLAGS' in str(entry[1])
               for entry in application.state.fake_imap)
    # Desfazer volta no Monitor e no servidor.
    assert client.post(f'/emails/{email_id}/undo-read',
                       headers=HEADERS).status_code == 200
    with Session(application.state.engine) as db:
        message = db.get(Email, email_id)
        assert not message.monitor_read and not message.imap_seen
    assert any(entry[0] == 'STORE' and '-FLAGS' in str(entry[1])
               for entry in application.state.fake_imap)


def test_acao_cria_demanda_sem_duplicar_e_feedback_ensina(app):
    application, client = app
    seed(application, subject='Orçamento 123', importancia='acao',
         categoria='orcamento', criar=True, uid=20)
    triage.run_pending(application.state.engine, application.state.vault,
                       lambda h, p: FakeConnection(application.state.fake_imap))
    triage.run_pending(application.state.engine, application.state.vault,
                       lambda h, p: FakeConnection(application.state.fake_imap))
    with Session(application.state.engine) as db:
        demands = db.exec(select(Demand)).all()
        assert len(demands) == 1
        demand = demands[0]
        assert demand.origin_kind == 'email' and demand.created_by == 'triagem'
        assert demand.contact.startswith('Ana')
        demand_id = demand.id
    # "Não replicar assim": fecha e aprende domínio+assunto.
    response = client.post(f'/demands/{demand_id}/feedback',
                           json={'verdict': 'nao_replicar'}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()['rule']['kind'] == 'suprimir'
    seed(application, subject='Orçamento 999', importancia='acao',
         categoria='orcamento', criar=True, uid=21)
    counts = triage.run_pending(application.state.engine,
                                application.state.vault,
                                lambda h, p: FakeConnection(application.state.fake_imap))
    assert counts.get('suprimido') == 1
    with Session(application.state.engine) as db:
        assert len(db.exec(select(Demand)).all()) == 1  # não replicou
        rule = db.exec(select(TriageRule)).one()
        assert rule.hits == 1
    # Regra visível e removível.
    rules = client.get('/triage/rules', headers=HEADERS).json()
    assert len(rules) == 1
    assert client.delete(f"/triage/rules/{rules[0]['id']}",
                         headers=HEADERS).status_code == 204
    assert client.get('/triage/rules', headers=HEADERS).json() == []
    log = client.get('/triage/log', headers=HEADERS).json()
    assert {row['action'] for row in log} >= {'demanda', 'suprimido'}


def test_importante_incerto_vira_decisao_sem_marcar_lido(app):
    application, client = app
    email_id = seed(application, importancia='importante', criar=False, uid=30)
    counts = triage.run_pending(application.state.engine,
                                application.state.vault,
                                lambda h, p: FakeConnection(application.state.fake_imap))
    assert counts['decisao'] == 1
    with Session(application.state.engine) as db:
        message = db.get(Email, email_id)
        assert not message.monitor_read and not message.imap_seen
        assert db.exec(select(Suggestion).where(
            Suggestion.status == 'pendente')).first()


def test_provisional_espera_qwen_mas_publicidade_sai(app):
    application, _ = app
    seed(application, importancia='revisar', provisional=True, uid=40)
    seed(application, sender='Boletim <news@boletim.example>',
         subject='Novidades', importancia='info', categoria='publicidade',
         provisional=True, bulk=True, uid=41)
    counts = triage.run_pending(application.state.engine,
                                application.state.vault,
                                lambda h, p: FakeConnection(application.state.fake_imap))
    assert counts['espera'] == 1 and counts['lido'] == 1


def test_feedback_urgencia_rebaixa_e_prioriza(app):
    application, client = app
    seed(application, subject='Pedido um', importancia='acao', criar=True, uid=50)
    triage.run_pending(application.state.engine, application.state.vault,
                       lambda h, p: FakeConnection(application.state.fake_imap))
    with Session(application.state.engine) as db:
        demand_id = db.exec(select(Demand)).one().id
    client.post(f'/demands/{demand_id}/feedback',
                json={'verdict': 'nao_urgente'}, headers=HEADERS)
    seed(application, subject='Pedido dois', importancia='acao', criar=True, uid=51)
    triage.run_pending(application.state.engine, application.state.vault,
                       lambda h, p: FakeConnection(application.state.fake_imap))
    with Session(application.state.engine) as db:
        demands = db.exec(select(Demand).order_by(Demand.id)).all()
        assert demands[1].priority == 'normal'
        assert 'rebaixado' in [log.action for log in
                               db.exec(select(TriageLog)).all()]


def test_configuracao_padrao_ligada_e_desligavel(app):
    application, client = app
    settings = client.get('/settings', headers=HEADERS).json()
    assert settings['triage_auto'] is True
    assert settings['triage_mark_imap'] is True
    client.put('/settings', json={'triage_mark_imap': False}, headers=HEADERS)
    seed(application, uid=60)
    counts = triage.run_pending(application.state.engine,
                                application.state.vault,
                                lambda h, p: FakeConnection(application.state.fake_imap))
    assert counts['lido'] == 1 and counts['imap'] == 0
    with Session(application.state.engine) as db:
        message = db.exec(select(Email)).one()
        assert message.monitor_read and not message.imap_seen


def test_agenda_sem_conta_explica_o_motivo(app):
    _, client = app
    data = client.get('/agenda/events', headers=HEADERS).json()
    assert data['google']['connected'] is False
    assert data['google']['diagnosis'] == 'nao_conectado'
    assert data['google']['window_start'] and data['google']['window_end']
