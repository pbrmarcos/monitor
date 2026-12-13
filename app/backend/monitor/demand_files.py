"""Anexos de demanda organizados na pasta do Monitor.

Estrutura por frente/tipo/ano, dentro da base de conhecimento (o índice
enxerga tudo), ex.:
  Base de conhecimento/Pessoal/Saúde/Exames de sangue/
      2026-12-12 - Exame de sangue - solicitado por Dr. Armando.pdf
  Base de conhecimento/Rocha Comercial/Orçamentos/2026/
      Orçamento - Cliente X - 2026-12-13 - nº 45915.pdf

Nunca sobrescreve (sufixo em colisão), nunca move/apaga o original do
usuário — o que existe aqui é uma cópia organizada. Remover o anexo da
demanda não apaga a cópia sem confirmação explícita (delete_file=true).
Anexo pessoal (saúde/família/finanças/casa) fica local: para a ponte do
Emerson vão só metadados (tipo, data, quem solicitou), nunca o arquivo
nem texto extraído.
"""
import base64
import hashlib
import re
import unicodedata
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from . import knowledge
from .models import Demand, DemandAttachment, Event, as_utc

MAX_BYTES = 25 * 1024 * 1024
PERSONAL_FRONTS = {101: 'Família', 102: 'Saúde', 103: 'Finanças', 104: 'Casa'}
WORK_FRONTS = {1: 'Rocha Comercial', 2: 'Nextlink', 3: 'Carteira Pronta',
               4: 'WebQ'}

# (palavras, tipo, pasta do tipo)
KINDS = [
    (('exame de sangue', 'hemograma', 'sangue'), 'Exame de sangue',
     'Exames de sangue'),
    (('ultrassom', 'ultrassonografia'), 'Ultrassom', 'Ultrassonografias'),
    (('orcamento', 'proposta comercial', 'proposta'), 'Orçamento',
     'Orçamentos'),
    (('nota fiscal', 'nfe', 'nf-e'), 'Nota fiscal', 'Notas fiscais'),
    (('contrato',), 'Contrato', 'Contratos'),
    (('comprovante', 'recibo'), 'Comprovante', 'Comprovantes'),
    (('receita', 'prescricao'), 'Receita', 'Receitas'),
    (('atestado',), 'Atestado', 'Atestados'),
    (('exame', 'laudo', 'resultado'), 'Exame', 'Exames'),
    (('boleto',), 'Boleto', 'Boletos'),
]


def _norm(text: str) -> str:
    text = unicodedata.normalize('NFKD', (text or '').lower())
    return ''.join(c for c in text if not unicodedata.combining(c))


def _clean(text: str, limit: int = 80) -> str:
    text = re.sub(r'[\\/:*?"<>|]+', ' ', text or '')
    return re.sub(r'\s+', ' ', text).strip(' .-')[:limit]


def infer_kind(original_name: str, demand: Demand) -> tuple[str, str]:
    haystack = _norm(f'{original_name} {demand.title}')
    for words, kind, folder in KINDS:
        if any(word in haystack for word in words):
            return kind, folder
    return 'Documento', 'Documentos'


def infer_date(original_name: str) -> date:
    match = re.search(r'(20\d{2})[-_](\d{2})[-_](\d{2})', original_name)
    if match:
        try:
            return date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            pass
    match = re.search(r'(\d{2})[-_](\d{2})[-_](20\d{2})', original_name)
    if match:
        try:
            return date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            pass
    return date.today()


def infer_number(original_name: str, demand: Demand) -> str:
    for text in (original_name, demand.title):
        match = re.search(r'(?:n[ºo°.]?|numero|#)\s*(\d{3,})', _norm(text))
        if match:
            return match.group(1)
    match = re.search(r'\b(\d{4,6})\b', Path(original_name).stem)
    return match.group(1) if match else ''


def infer_requested_by(demand: Demand) -> str:
    match = re.search(r'(Dr\.?|Dra\.?)\s+([A-ZÀ-Ú][\wÀ-ú]+(?:\s+[A-ZÀ-Ú][\wÀ-ú]+)?)',
                      f'{demand.title} {demand.summary}')
    return f'{match.group(1)} {match.group(2)}' if match else ''


def infer_person(demand: Demand) -> str:
    contact = re.sub(r'<[^>]+>', '', demand.contact or '').strip()
    contact = re.sub(r'[\d()+.\-\s]{8,}$', '', contact).strip(' -·')
    if contact and '@' not in contact and not contact.startswith('Agenda'):
        return _clean(contact, 60)
    return ''


def folder_for(files_dir: Path, demand: Demand, kind_folder: str,
               doc_date: date) -> Path:
    base = knowledge.root(files_dir)
    if demand.front_id in PERSONAL_FRONTS:
        # Pessoal/Saúde/Exames de sangue (sem ano: exame se acha pelo tipo)
        return (base / 'Pessoal' / PERSONAL_FRONTS[demand.front_id]
                / kind_folder)
    project = WORK_FRONTS.get(demand.front_id, 'Pessoal')
    return base / project / kind_folder / str(doc_date.year)


def file_name(kind: str, person: str, doc_date: date, number: str,
              requested_by: str, suffix: str, personal: bool) -> str:
    if personal:
        parts = [doc_date.isoformat(), kind]
        if requested_by:
            parts.append(f'solicitado por {requested_by}')
        elif person:
            parts.append(person)
    else:
        parts = [kind]
        if person:
            parts.append(person)
        parts.append(doc_date.isoformat())
        if number:
            parts.append(f'nº {number}')
    return _clean(' - '.join(parts), 160) + suffix.lower()


def _unique_path(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    counter = 2
    while target.exists():
        target = folder / f'{Path(name).stem} ({counter}){Path(name).suffix}'
        counter += 1
    return target


def out(item: DemandAttachment) -> dict:
    return {**item.model_dump(), 'created_at': as_utc(item.created_at),
            'doc_date': item.doc_date.isoformat() if item.doc_date else None,
            'file_name': Path(item.organized_path).name
            if item.organized_path else item.original_name}


class AttachmentInput(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    data: str = Field(min_length=1)  # base64
    kind: str = Field(default='', max_length=60)
    person: str = Field(default='', max_length=80)
    doc_date: date | None = None
    number: str = Field(default='', max_length=30)
    requested_by: str = Field(default='', max_length=80)


class AttachmentPatch(BaseModel):
    kind: str | None = Field(default=None, max_length=60)
    person: str | None = Field(default=None, max_length=80)
    doc_date: date | None = None
    number: str | None = Field(default=None, max_length=30)
    requested_by: str | None = Field(default=None, max_length=80)


def personal_metadata_summary(db: Session, limit: int = 12) -> str:
    """Só metadados de anexos pessoais para o Emerson. Nunca o arquivo."""
    rows = db.exec(select(DemandAttachment).where(
        DemandAttachment.personal == True)  # noqa: E712
        .order_by(DemandAttachment.id.desc()).limit(limit)).all()
    if not rows:
        return ''
    lines = []
    for row in rows:
        when = row.doc_date.isoformat() if row.doc_date else 'sem data'
        extra = f', solicitado por {row.requested_by}' if row.requested_by else ''
        lines.append(f'- {row.kind} de {when}{extra} (arquivo local, '
                     'não enviado)')
    return 'Documentos pessoais arquivados localmente (só metadados):\n' \
        + '\n'.join(lines)


def router(engine, session, files_dir_of, demo):
    api = APIRouter()

    def _demand(db, identifier):
        demand = db.get(Demand, identifier)
        if not demand:
            raise HTTPException(404, 'Demanda não encontrada.')
        return demand

    def _files_dir(db) -> Path:
        folder, _source = files_dir_of(db)
        if not folder:
            raise HTTPException(
                409, 'Configure a pasta de arquivos do Monitor em '
                     'Configurações para anexar arquivos organizados.')
        return Path(folder)

    def _place(db, demand, item: DemandAttachment, content: bytes | None):
        folder_root = _files_dir(db)
        kind, kind_folder = (item.kind, dict(
            (k, f) for _w, k, f in KINDS).get(item.kind, item.kind + 's'
                                              if not item.kind.endswith('s')
                                              else item.kind))
        doc_date = item.doc_date or date.today()
        folder = folder_for(folder_root, demand, kind_folder, doc_date)
        suffix = Path(item.original_name).suffix or '.bin'
        name = file_name(kind, item.person, doc_date, item.number,
                         item.requested_by, suffix, item.personal)
        target = _unique_path(folder, name)
        if content is not None:
            target.write_bytes(content)
        else:
            current = folder_root / item.organized_path
            if current.is_file() and current.resolve() != target.resolve():
                current.replace(target)
            elif not current.is_file():
                raise HTTPException(410, 'Arquivo organizado não encontrado '
                                         'na pasta do Monitor.')
        item.organized_path = str(target.relative_to(folder_root))
        return item

    @api.get('/demands/{identifier}/attachments')
    def list_attachments(identifier: int, db: Session = Depends(session)):
        _demand(db, identifier)
        rows = db.exec(select(DemandAttachment).where(
            DemandAttachment.demand_id == identifier)
            .order_by(DemandAttachment.id.desc())).all()
        return [out(row) for row in rows]

    @api.post('/demands/{identifier}/attachments', status_code=201)
    def add_attachment(identifier: int, payload: AttachmentInput,
                       db: Session = Depends(session)):
        if demo:
            raise HTTPException(409, 'Anexos reais indisponíveis na '
                                     'demonstração.')
        demand = _demand(db, identifier)
        try:
            content = base64.b64decode(payload.data, validate=True)
        except ValueError:
            raise HTTPException(422, 'Arquivo inválido.') from None
        if len(content) > MAX_BYTES:
            raise HTTPException(413, 'Arquivo maior que 25 MB.')
        kind, _folder = infer_kind(payload.name, demand)
        item = DemandAttachment(
            demand_id=demand.id, original_name=Path(payload.name).name,
            kind=_clean(payload.kind) or kind,
            person=_clean(payload.person) or infer_person(demand),
            doc_date=payload.doc_date or infer_date(payload.name),
            number=_clean(payload.number, 30)
            or infer_number(payload.name, demand),
            requested_by=_clean(payload.requested_by)
            or infer_requested_by(demand),
            personal=demand.front_id in PERSONAL_FRONTS,
            size=len(content), sha256=hashlib.sha256(content).hexdigest())
        _place(db, demand, item, content)
        db.add(item)
        db.flush()
        db.add(Event(demand_id=demand.id, description=(
            f'Arquivo anexado e organizado: {Path(item.organized_path).name} '
            f'(original: {item.original_name}).')))
        db.commit()
        db.refresh(item)
        return out(item)

    @api.put('/demands/{identifier}/attachments/{attachment_id}')
    def correct_attachment(identifier: int, attachment_id: int,
                           payload: AttachmentPatch,
                           db: Session = Depends(session)):
        demand = _demand(db, identifier)
        item = db.get(DemandAttachment, attachment_id)
        if not item or item.demand_id != demand.id:
            raise HTTPException(404, 'Anexo não encontrado.')
        for key, value in payload.model_dump(exclude_unset=True).items():
            if value is not None:
                setattr(item, key, _clean(value) if isinstance(value, str)
                        else value)
        _place(db, demand, item, None)  # renomeia/move a cópia organizada
        db.add(item)
        db.add(Event(demand_id=demand.id, description=(
            f'Anexo corrigido e reorganizado: '
            f'{Path(item.organized_path).name}.')))
        db.commit()
        db.refresh(item)
        return out(item)

    @api.get('/demands/{identifier}/attachments/{attachment_id}/download')
    def download(identifier: int, attachment_id: int,
                 db: Session = Depends(session)):
        _demand(db, identifier)
        item = db.get(DemandAttachment, attachment_id)
        if not item or item.demand_id != identifier:
            raise HTTPException(404, 'Anexo não encontrado.')
        path = _files_dir(db) / item.organized_path
        if not path.is_file():
            raise HTTPException(410, 'Arquivo organizado não encontrado.')
        return FileResponse(path, filename=path.name)

    @api.delete('/demands/{identifier}/attachments/{attachment_id}',
                status_code=204)
    def remove(identifier: int, attachment_id: int,
               delete_file: bool = False,
               db: Session = Depends(session)):
        """Sem delete_file, só desvincula; a cópia organizada fica."""
        _demand(db, identifier)
        item = db.get(DemandAttachment, attachment_id)
        if not item or item.demand_id != identifier:
            raise HTTPException(404, 'Anexo não encontrado.')
        if delete_file:
            path = _files_dir(db) / item.organized_path
            if path.is_file():
                path.unlink()
        db.add(Event(demand_id=identifier, description=(
            f'Anexo removido da demanda: {Path(item.organized_path).name}'
            + (' (arquivo organizado apagado).' if delete_file
               else ' (arquivo organizado mantido na pasta).'))))
        db.delete(item)
        db.commit()

    return api
