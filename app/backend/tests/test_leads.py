"""Leads/CRM Rocha: pipeline, limite diário, opt-out, sem envio ativo."""
from fastapi.testclient import TestClient

from monitor.main import create_app
from monitor.secrets_store import MemoryStore

HEADERS = {'Authorization': 'Bearer sessao'}


def test_pipeline_limit_optout_and_templates(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    with TestClient(app, headers=HEADERS) as api:
        data = api.get('/leads').json()
        assert data['active_sending'] is False
        assert 'nenhum envio ativo' in data['status']
        device = api.post('/leads/devices', json={
            'name': 'Celular do Emerson', 'agent': 'emerson'}).json()
        assert device['status'] == 'aguardando_chip'
        assert device['daily_limit'] == 35
        # Limite fora da faixa segura é recusado.
        assert api.post('/leads/devices', json={
            'name': 'X', 'daily_limit': 80}).status_code == 422
        lead = api.post('/leads', json={
            'company': 'Indústria Exemplo', 'brand': 'Inebrás',
            'phone': '47 99999-0000'}).json()
        assert lead['stage'] == 'novo' and lead['owner'] == 'emerson'
        # Registro manual de contato novo move para contatado e conta no dia.
        msg = api.post(f"/leads/{lead['id']}/messages", json={
            'text': 'Primeiro contato (manual)', 'direction': 'enviada_manual',
            'device_id': device['id'], 'is_new_contact': True})
        assert msg.status_code == 201, msg.text
        data = api.get('/leads').json()
        assert data['leads'][0]['stage'] == 'contatado'
        assert data['devices'][0]['new_today'] == 1
        assert data['metrics']['by_stage']['contatado'] == 1
        # Opt-out bloqueia contato novo em todo o fluxo.
        api.post(f"/leads/{lead['id']}/opt-out")
        blocked = api.post(f"/leads/{lead['id']}/messages", json={
            'text': 'Tentativa', 'device_id': device['id'],
            'is_new_contact': True})
        assert blocked.status_code == 409
        # Modelo nasce sem aprovação; aprovação é do Marcos.
        template = api.post('/leads/templates', json={
            'brand': 'Inebrás', 'title': 'Abertura',
            'text': 'Olá, sou o Emerson, da Rocha Comercial...'}).json()
        assert template['approved'] is False
        approved = api.post(
            f"/leads/templates/{template['id']}/approve").json()
        assert approved['approved'] is True


def test_daily_limit_blocks_softly(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    with TestClient(app, headers=HEADERS) as api:
        device = api.post('/leads/devices', json={
            'name': 'Celular', 'daily_limit': 30}).json()
        for index in range(30):
            lead = api.post('/leads', json={
                'company': f'Empresa {index}'}).json()
            result = api.post(f"/leads/{lead['id']}/messages", json={
                'text': 'Contato', 'device_id': device['id'],
                'is_new_contact': True})
            assert result.status_code == 201
        lead = api.post('/leads', json={'company': 'Empresa 31'}).json()
        blocked = api.post(f"/leads/{lead['id']}/messages", json={
            'text': 'Contato', 'device_id': device['id'],
            'is_new_contact': True})
        assert blocked.status_code == 409
        assert 'Limite diário' in blocked.json()['detail']


def test_whatsapp_notify_config_and_quiet(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    with TestClient(app, headers=HEADERS) as api:
        config = api.get('/notifications/whatsapp').json()
        assert config['enabled'] is False
        assert 'nenhum envio ativo' in config['state']
        saved = api.put('/notifications/whatsapp', json={
            'enabled': True, 'types': {'redes_sociais': False},
            'quiet_start': '22:00', 'quiet_end': '07:00'}).json()
        assert saved['enabled'] is True
        assert saved['types']['redes_sociais'] is False
        assert saved['types']['decisoes'] is True
