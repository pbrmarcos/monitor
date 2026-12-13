"""Demandas de preparação a partir da agenda, com aprendizado."""
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from monitor import prep
from monitor.main import create_app
from monitor.models import AgendaEvent, Demand, TriageRule, now
from monitor.secrets_store import MemoryStore

HEADERS = {'Authorization': 'Bearer sessao'}


def entry(title, days=3, ref='google:abc', **kw):
    start = now() + timedelta(days=days)
    return {'ref': ref, 'title': title, 'starts_at': start,
            'all_day': False, 'front_id': None, 'location': kw.get('location', ''),
            'description': kw.get('description', ''), 'status': 'pendente'}


def test_health_and_trip_prep_demands_dedupe_and_explain(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    with TestClient(app, headers=HEADERS):
        with Session(app.state.engine) as db:
            created = prep.generate(db, [
                entry('Ultrassom', 2, 'google:us1', location='Ultramater'),
                entry('Férias em Laguna — Boião e Farol de Santa Marta', 20,
                      'google:ferias'),
                entry('Bloco de foco', 1, 'event:9'),
            ])
            db.commit()
            assert created == 2
            demands = db.exec(select(Demand)).all()
            ultra = next(d for d in demands if 'Ultrassom' in d.title)
            assert ultra.origin_kind == 'agenda' and ultra.front_id == 102
            assert 'carteirinha' in ultra.summary
            assert ultra.due < (now() + timedelta(days=2)).date()
            trip = next(d for d in demands if 'viagem' in d.title)
            assert 'Boião' in trip.summary and 'Farol' in trip.summary
            # De novo: não duplica.
            assert prep.generate(db, [entry('Ultrassom', 2, 'google:us1')]) == 0
            db.commit()


def test_feedback_suppresses_future_prep(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    with TestClient(app, headers=HEADERS) as api:
        with Session(app.state.engine) as db:
            prep.generate(db, [entry('Consulta pré-natal', 2, 'google:c1')])
            db.commit()
            demand = db.exec(select(Demand)).first()
            demand_id = demand.id
        result = api.post(f'/demands/{demand_id}/feedback',
                          json={'verdict': 'nao_replicar'})
        assert result.status_code == 200, result.text
        with Session(app.state.engine) as db:
            rule = db.exec(select(TriageRule)).first()
            assert rule.match_type == 'agenda_padrao' and rule.kind == 'suprimir'
            # Mesmo padrão de título não nasce de novo; outra categoria sim.
            assert prep.generate(db, [
                entry('Consulta pré-natal', 5, 'google:c2')]) == 0
            assert prep.generate(db, [
                entry('Exame de sangue', 5, 'google:c3')]) == 1
            db.commit()


def test_local_event_prep_via_agenda_listing(tmp_path):
    app = create_app(tmp_path / 'dados', 'sessao', False,
                     secret_store=MemoryStore())
    with TestClient(app, headers=HEADERS) as api:
        with Session(app.state.engine) as db:
            db.add(AgendaEvent(
                title='Consulta com obstetra',
                starts_at=now() + timedelta(days=2),
                ends_at=now() + timedelta(days=2, hours=1), front_id=102))
            db.commit()
        assert api.get('/agenda/events').status_code == 200
        demands = api.get('/demands').json()
        prep_demands = [d for d in demands if d.get('origin_kind') == 'agenda']
        assert len(prep_demands) == 1
        assert 'carteirinha' in prep_demands[0]['summary']
