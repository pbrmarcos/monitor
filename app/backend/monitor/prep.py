"""Demandas de preparação a partir da agenda.

Compromisso que exige preparo (exame/consulta, férias, reserva, reunião)
gera UMA demanda explicada, com prazo antes do compromisso, origem
visível (agenda) e o mesmo feedback/aprendizado da triagem de e-mails:
"não é demanda" suprime a categoria, "não replicar assim" suprime o
padrão do título. Sem duplicar: a chave é o compromisso.
"""
import re
import unicodedata
from datetime import timedelta

from sqlmodel import Session, select

from .models import AgendaEvent, Demand, Event, TriageRule, as_utc, now
from .triage import subject_pattern

WINDOW_DAYS = 45

# categoria -> (palavras, frente pessoal padrão, dias de antecedência,
#               título da demanda, checklist)
CATEGORIES = [
    ('saude',
     ('ultrassom', 'ultrassonografia', 'consulta', 'exame', 'pre-natal',
      'prenatal', 'obstetra', 'medico', 'dentista', 'vacina', 'laboratorio',
      'clinica', 'hospital', 'cardiologista', 'pediatra', 'ginecologista'),
     102, 1, 'Preparar: {title}',
     'Separar carteirinha do plano (Unimed), documento com foto e os '
     'exames/resultados anteriores. Confirmar endereço e horário e sair '
     'com folga.'),
    ('viagem',
     ('ferias', 'viagem', 'florianopolis', 'laguna', 'hotel', 'pousada',
      'voo', 'aeroporto', 'praia', 'barco pirata', 'farol', 'boiao'),
     101, 7, 'Preparar viagem: {title}',
     'Conferir hospedagem e roteiro, separar documentos e o que levar.'),
    ('reserva',
     ('restaurante', 'reserva', 'jantar', 'almoco em', 'mesa'),
     101, 3, 'Reservar/confirmar: {title}',
     'Reservar a mesa (ou confirmar a reserva) e anotar horário e endereço.'),
    ('trabalho',
     ('reuniao', 'visita a cliente', 'visita ao cliente', 'apresentacao',
      'proposta', 'treinamento', 'demonstracao'),
     None, 1, 'Preparar: {title}',
     'Revisar material/proposta, confirmar horário e endereço e separar '
     'o que precisa levar.'),
    ('familia',
     ('aniversario', 'festa', 'casamento', 'batizado', 'formatura'),
     101, 3, 'Preparar: {title}',
     'Confirmar presença, providenciar presente e separar a roupa.'),
    ('financas',
     ('pagamento', 'vencimento', 'boleto', 'imposto', 'ipva', 'iptu'),
     103, 2, 'Pagar/conferir: {title}',
     'Conferir valor e código de barras/Pix antes do vencimento.'),
]

# Dicas específicas quando o compromisso cita o lugar/atividade.
HINTS = [
    ('boiao', 'Reservar mesa no Boião para um dia calmo, fora do rush.'),
    ('farol', 'Agendar a visita ao interior do Farol de Santa Marta por '
              'e-mail, com antecedência.'),
    ('pesca', 'Conferir a licença de pesca e separar o material.'),
    ('barco pirata', 'Confirmar horário e ingressos do Barco Pirata.'),
    ('ultrassom', 'Levar exames anteriores e chegar 15 minutos antes.'),
]


def _norm(text: str) -> str:
    text = unicodedata.normalize('NFKD', (text or '').lower())
    return ''.join(c for c in text if not unicodedata.combining(c))


def classify(title: str, description: str = '', location: str = ''):
    haystack = _norm(f'{title} {location}')
    for category, words, front, lead, template, checklist in CATEGORIES:
        if any(word in haystack for word in words):
            return category, front, lead, template, checklist
    # Sem categoria conhecida, só se a descrição pede ação explícita.
    if re.search(r'\b(levar|reservar|agendar|confirmar|comprar|separar)\b',
                 _norm(description)):
        return ('geral', 101, 2, 'Preparar: {title}',
                'Resolver o que a descrição do compromisso pede.')
    return None


def _rules(db):
    return db.exec(select(TriageRule).where(
        TriageRule.active == True)).all()  # noqa: E712


def _verdict(rules, category, title):
    """suprimir | priorizar | rebaixar | '' conforme regras aprendidas."""
    pattern = subject_pattern(title)
    found = ''
    for rule in rules:
        if rule.match_type == 'agenda_categoria' and rule.pattern == category:
            if rule.kind == 'suprimir':
                return 'suprimir'
            found = rule.kind
        elif rule.match_type == 'agenda_padrao' and rule.pattern == pattern:
            if rule.kind == 'suprimir':
                return 'suprimir'
            found = rule.kind
    return found


def generate(db: Session, entries, instant=None) -> int:
    """entries: itens da agenda unificada (locais e Google). Idempotente."""
    instant = as_utc(instant or now())
    rules = _rules(db)
    created = 0
    for entry in entries:
        starts = as_utc(entry['starts_at'])
        if starts < instant - timedelta(hours=12):
            continue
        if starts > instant + timedelta(days=WINDOW_DAYS):
            continue
        if entry.get('status') in ('cancelado', 'concluido'):
            continue
        found = classify(entry.get('title', ''), entry.get('description', ''),
                         entry.get('location', ''))
        if not found:
            continue
        category, front, lead, template, checklist = found
        ref = f"agenda:{category}:{entry.get('ref') or entry.get('title')}"
        if db.exec(select(Demand).where(Demand.origin_ref == ref)).first():
            continue
        verdict = _verdict(rules, category, entry['title'])
        if verdict == 'suprimir':
            continue
        hints = [text for word, text in HINTS
                 if word in _norm(f"{entry.get('title','')} "
                                  f"{entry.get('description','')} "
                                  f"{entry.get('location','')}")]
        when = starts.strftime('%d/%m/%Y')
        if not entry.get('all_day'):
            when += starts.strftime(' às %H:%M')
        summary = (f"Preparação para o compromisso “{entry['title']}” "
                   f"({when}"
                   + (f", {entry['location']}" if entry.get('location') else '')
                   + f"). {checklist}"
                   + (' ' + ' '.join(hints) if hints else ''))
        due = (starts - timedelta(days=lead)).date()
        if due < instant.date():
            due = instant.date()
        demand = Demand(
            title=template.format(title=entry['title'])[:200],
            front_id=entry.get('front_id') or front or 101,
            contact=f"Agenda · {category}",
            channel='agenda', origin_kind='agenda', origin_ref=ref,
            created_by='agenda', stage='novo',
            priority='alta' if verdict == 'priorizar' else 'normal',
            due=due, next_action=checklist, summary=summary)
        db.add(demand)
        db.flush()
        db.add(Event(demand_id=demand.id, description=(
            f'Demanda de preparação gerada automaticamente da agenda '
            f'({entry["title"]}, {when}).')))
        created += 1
    return created


def run_local(engine) -> int:
    """Varre compromissos locais (o Google entra pela tela da agenda)."""
    with Session(engine) as db:
        entries = [{
            'ref': f'event:{e.id}', 'title': e.title,
            'starts_at': e.starts_at, 'all_day': e.all_day,
            'front_id': e.front_id, 'location': e.location,
            'description': e.description, 'status': e.status,
        } for e in db.exec(select(AgendaEvent).where(
            AgendaEvent.status == 'pendente')).all()]
        created = generate(db, entries)
        db.commit()
        return created
