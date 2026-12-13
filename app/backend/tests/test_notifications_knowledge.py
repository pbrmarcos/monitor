"""Central de notificações, projetos conectados e base de conhecimento."""
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session

from monitor import knowledge
from monitor.main import create_app
from monitor.models import (AgendaEvent, Email, EmailAccount, EmailAnalysis,
                            EmersonSuggestion, Site, SiteIncident, now)
from monitor.secrets_store import MemoryStore

HEADERS = {'Authorization': 'Bearer session'}


def make_api(tmp_path):
    app = create_app(tmp_path / 'dados', 'session', False,
                     secret_store=MemoryStore())
    return app


def test_notification_center_generates_dedupes_and_dismisses(tmp_path):
    app = make_api(tmp_path)
    with TestClient(app, headers=HEADERS) as api:
        with Session(app.state.engine) as db:
            account = EmailAccount(front_id=1, address='contato@rocha.example',
                                   host='imap.example', username='contato',
                                   keyring_ref='x', status='erro',
                                   status_detail='Senha recusada')
            db.add(account)
            db.flush()
            message = Email(account_id=account.id, message_id='<1>',
                            sender='Cliente <c@example.com>',
                            subject='Orçamento urgente', date=now())
            db.add(message)
            db.flush()
            db.add(EmailAnalysis(email_id=message.id, importancia='acao',
                                 resumo='Pede orçamento', provisional=False))
            site = Site(name='Rocha', url='https://rocha.example', front_id=1)
            db.add(site)
            db.flush()
            db.add(SiteIncident(site_id=site.id, detail='HTTP 503'))
            db.add(EmersonSuggestion(
                source_key='s1', suggestion_id='s1', kind='demanda',
                title='Criar demanda do orçamento', front_id=1))
            db.add(AgendaEvent(title='Reunião com cliente',
                               starts_at=now() + timedelta(minutes=30),
                               ends_at=now() + timedelta(minutes=90),
                               front_id=1))
            db.commit()
        first = api.get('/notifications').json()
        kinds = {n['kind'] for n in first}
        assert {'email', 'site', 'decisao', 'compromisso',
                'sincronizacao'} <= kinds
        assert any(n['severity'] == 'critica' and n['action_page'] == 'Sites'
                   for n in first)
        assert api.get('/notifications/summary').json()['unread'] == len(first)
        # Gerar de novo não duplica.
        assert len(api.get('/notifications').json()) == len(first)
        # Atualização disponível: uma vez por versão.
        assert api.post('/notifications/update-available',
                        json={'version': '0.14.0-alpha.3'}).json()['created']
        assert not api.post('/notifications/update-available',
                            json={'version': '0.14.0-alpha.3'}).json()['created']
        # Dispensar some da lista e não renasce.
        target = next(n for n in first if n['kind'] == 'email')
        assert api.post(f"/notifications/{target['id']}/dismiss").status_code == 204
        remaining = api.get('/notifications').json()
        assert all(n['id'] != target['id'] for n in remaining)
        assert api.post('/notifications/read-all').status_code == 204
        assert api.get('/notifications/summary').json()['unread'] == 0


def test_knowledge_structure_index_search_and_profile(tmp_path):
    app = make_api(tmp_path)
    cloud = tmp_path / 'OneDrive' / 'Monitor'
    with TestClient(app, headers=HEADERS) as api:
        assert api.put('/storage', json={'files_dir': str(cloud)}).status_code == 200
        before = api.get('/knowledge').json()
        assert not before['exists']
        created = api.post('/knowledge/structure').json()
        assert created['exists']
        for name in ('Rocha Comercial', 'Nextlink', 'Carteira Pronta',
                     'WebQ', 'Pessoal'):
            assert (cloud / 'Base de conhecimento' / name).is_dir()
        doc = (cloud / 'Base de conhecimento' / 'Rocha Comercial'
               / 'tabela-inebras.md')
        doc.write_text('# Inebrás\nEscovas industriais e prazos de entrega.',
                       encoding='utf-8')
        (cloud / 'Base de conhecimento' / 'Nextlink' / 'notas.txt').write_text(
            'Sites por assinatura WebQ.', encoding='utf-8')
        overview = api.get('/knowledge', params={'query': 'inebrás'}).json()
        rocha = next(p for p in overview['projects'] if p['front_id'] == 1)
        assert rocha['count'] == 1
        assert 'Escovas industriais' in rocha['files'][0]['summary']
        assert 'Inebrás' in rocha['generated_profile']
        saved = api.put('/knowledge/1/profile',
                        json={'profile': 'Rocha representa Inebrás.'}).json()
        assert saved['profile'] == 'Rocha representa Inebrás.'
        with Session(app.state.engine) as db:
            context = knowledge.context_for_emerson(db, cloud)
        assert 'Rocha representa Inebrás.' in context
        assert len(context) <= 4000
        # Estrutura de novo não apaga o arquivo existente.
        api.post('/knowledge/structure')
        assert doc.exists()


def test_connected_overview_standard_statuses(tmp_path):
    app = make_api(tmp_path)
    cloud = tmp_path / 'Monitor'
    with TestClient(app, headers=HEADERS) as api:
        api.put('/storage', json={'files_dir': str(cloud)})
        with Session(app.state.engine) as db:
            db.add(EmailAccount(front_id=2, address='contato@nextlink.example',
                                host='imap.example', username='contato',
                                keyring_ref='x', status='aguardando'))
            db.add(Site(name='Nextlink', url='https://nextlink.example',
                        front_id=2))
            db.commit()
        data = api.get('/connected').json()
        assert [p['project'] for p in data['projects']] == [
            'Rocha Comercial', 'Nextlink', 'Carteira Pronta', 'WebQ', 'Pessoal']
        nextlink = data['projects'][1]
        by_kind = {s['kind']: s for s in nextlink['services']}
        # Sem verificação ainda: nunca inventa "ok".
        assert by_kind['email']['status'] == 'sem_verificacao'
        assert by_kind['site']['status'] == 'sem_verificacao'
        assert by_kind['knowledge']['status'] == 'nao_conectado'
        pessoal = data['projects'][-1]
        agenda = next(s for s in pessoal['services'] if s['kind'] == 'agenda')
        assert agenda['status'] == 'nao_conectado'
