"""Anexos de demanda organizados, etapas e privacidade pessoal."""
import base64
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from monitor import demand_files, knowledge
from monitor.main import create_app
from monitor.secrets_store import MemoryStore

HEADERS = {'Authorization': 'Bearer sessao'}
PDF = base64.b64encode(b'%PDF-1.4 exame de sangue segredo').decode()


def make(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    return app


def demand_payload(**kw):
    base = {'title': 'Exame de sangue', 'front_id': 102,
            'contact': '', 'stage': 'novo',
            'summary': 'Solicitado por Dr. Armando na consulta.'}
    return {**base, **kw}


def test_conclude_attach_organize_reopen_waiting_and_collision(tmp_path):
    app = make(tmp_path)
    files = tmp_path / 'Monitor'
    with TestClient(app, headers=HEADERS) as api:
        assert api.put('/storage', json={'files_dir': str(files)}).status_code == 200
        demand = api.post('/demands', json=demand_payload()).json()
        # Concluir com um clique (etapa concluida), anexar depois.
        done = api.put(f"/demands/{demand['id']}",
                       json=demand_payload(stage='concluida')).json()
        assert done['stage'] == 'concluida'
        att = api.post(f"/demands/{demand['id']}/attachments", json={
            'name': 'exame-sangue-2026-12-12.pdf', 'data': PDF})
        assert att.status_code == 201, att.text
        att = att.json()
        assert att['file_name'] == (
            '2026-12-12 - Exame de sangue - solicitado por Dr. Armando.pdf')
        organized = files / att['organized_path']
        assert organized.is_file()
        assert 'Pessoal' in att['organized_path']
        assert 'Saúde' in att['organized_path']
        assert 'Exames de sangue' in att['organized_path']
        assert att['original_name'] == 'exame-sangue-2026-12-12.pdf'
        assert att['personal'] is True
        # Colisão: mesmo anexo de novo ganha sufixo, nunca sobrescreve.
        again = api.post(f"/demands/{demand['id']}/attachments", json={
            'name': 'exame-sangue-2026-12-12.pdf', 'data': PDF}).json()
        assert again['file_name'].endswith('(2).pdf')
        # Reabrir e mover para Aguardando retorno preserva anexos/histórico.
        api.put(f"/demands/{demand['id']}",
                json=demand_payload(stage='acompanhar'))
        moved = api.put(f"/demands/{demand['id']}",
                        json=demand_payload(stage='aguardando_retorno')).json()
        assert moved['stage'] == 'aguardando_retorno'
        listed = api.get(f"/demands/{demand['id']}/attachments").json()
        assert len(listed) == 2
        events = api.get(f"/demands/{demand['id']}/events").json()
        assert any('organizado' in e['description'] for e in events)
        # Remover anexo sem confirmação mantém o arquivo organizado.
        assert api.delete(
            f"/demands/{demand['id']}/attachments/{again['id']}"
        ).status_code == 204
        assert (files / again['organized_path']).is_file()
        # Download funciona.
        download = api.get(
            f"/demands/{demand['id']}/attachments/{att['id']}/download")
        assert download.status_code == 200
        assert download.content.startswith(b'%PDF')


def test_budget_organized_by_project_year_and_correction(tmp_path):
    app = make(tmp_path)
    files = tmp_path / 'Monitor'
    with TestClient(app, headers=HEADERS) as api:
        api.put('/storage', json={'files_dir': str(files)})
        demand = api.post('/demands', json={
            'title': 'Orçamento para Cliente X', 'front_id': 1,
            'contact': 'Cliente X 47 99999-0000', 'stage': 'preparar_proposta',
        }).json()
        att = api.post(f"/demands/{demand['id']}/attachments", json={
            'name': 'orcamento-45915.pdf', 'data': PDF,
            'doc_date': '2026-12-13'}).json()
        assert att['file_name'] == 'Orçamento - Cliente X - 2026-12-13 - nº 45915.pdf'
        assert 'Rocha Comercial' in att['organized_path']
        assert 'Orçamentos' in att['organized_path']
        assert '2026' in att['organized_path']
        # Correção manual renomeia/move a cópia.
        fixed = api.put(f"/demands/{demand['id']}/attachments/{att['id']}",
                        json={'person': 'Cliente Y'}).json()
        assert 'Cliente Y' in fixed['file_name']
        assert (files / fixed['organized_path']).is_file()
        assert not (files / att['organized_path']).exists()


def test_personal_attachment_metadata_only_for_emerson(tmp_path):
    app = make(tmp_path)
    files = tmp_path / 'Monitor'
    with TestClient(app, headers=HEADERS) as api:
        api.put('/storage', json={'files_dir': str(files)})
        demand = api.post('/demands', json=demand_payload()).json()
        api.post(f"/demands/{demand['id']}/attachments", json={
            'name': 'exame-sangue-2026-12-12.pdf', 'data': PDF})
        with Session(app.state.engine) as db:
            summary = demand_files.personal_metadata_summary(db)
            context = knowledge.context_for_emerson(db, files)
        assert 'Exame de sangue' in summary
        assert 'Dr. Armando' in summary
        assert 'segredo' not in summary and 'segredo' not in context
        # Índice da base enxerga o arquivo organizado em Pessoal.
        overview = api.get('/knowledge').json()
        pessoal = next(p for p in overview['projects']
                       if p['project'] == 'Pessoal')
        assert any('Exame de sangue' in f['name'] for f in pessoal['files'])
