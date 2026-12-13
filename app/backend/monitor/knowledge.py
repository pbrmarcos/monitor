"""Base de conhecimento por projeto, dentro da pasta de arquivos do Monitor.

Estrutura criada só por ação explícita (botão na tela Arquivos):

    <pasta do Monitor>/Base de conhecimento/
        Rocha Comercial/  Nextlink/  Carteira Pronta/  WebQ/  Pessoal/

O índice é somente leitura: nome, tipo, tamanho, modificado e um resumo
curto extraído localmente (.md/.txt/.csv/.json/.docx/.pdf via attachments).
Nada é apagado, movido ou enviado. Para a ponte do Emerson vão apenas o
perfil editável de cada projeto e metadados/resumos curtos — nunca o
arquivo inteiro nem credenciais.
"""
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlmodel import Session, select

from . import attachments
from .models import FRONTS, Setting

ROOT_NAME = 'Base de conhecimento'
PROJECTS = {1: 'Rocha Comercial', 2: 'Nextlink', 3: 'Carteira Pronta',
            4: 'WebQ', 101: 'Pessoal'}
MAX_FILES = 500
MAX_READ_BYTES = 2 * 1024 * 1024
SUMMARY_CHARS = 280
README = (
    'Base de conhecimento do Monitor\r\n\r\n'
    'Coloque aqui os arquivos de cada projeto, na pasta dele:\r\n'
    '  Rocha Comercial, Nextlink, Carteira Pronta, WebQ e Pessoal.\r\n\r\n'
    'O Monitor indexa nome, tipo, tamanho e um resumo curto de cada arquivo\r\n'
    'para você buscar e para o Emerson usar como contexto (só o perfil e os\r\n'
    'resumos, nunca o arquivo inteiro). Nada é apagado ou movido.\r\n'
)


class KnowledgeError(Exception):
    pass


def root(files_dir: Path | None) -> Path | None:
    return files_dir / ROOT_NAME if files_dir else None


def project_dir(files_dir: Path, front_id: int) -> Path:
    if front_id not in PROJECTS:
        raise KnowledgeError('Projeto desconhecido.')
    return root(files_dir) / PROJECTS[front_id]


def ensure_structure(files_dir: Path) -> dict:
    """Cria as pastas que faltam. Nunca apaga nem move nada existente."""
    base = root(files_dir)
    try:
        for name in PROJECTS.values():
            (base / name).mkdir(parents=True, exist_ok=True)
        note = base / 'LEIA-ME.txt'
        if not note.exists():
            note.write_text(README, encoding='utf-8-sig')
    except OSError:
        raise KnowledgeError(
            'Não foi possível criar as pastas da base de conhecimento.') from None
    return {'root': str(base),
            'projects': {str(front): str(base / name)
                         for front, name in PROJECTS.items()}}


def _summary(path: Path) -> str:
    if path.suffix.lower() not in ('.md', '.txt', '.csv', '.json',
                                   '.docx', '.pdf'):
        return ''
    try:
        if path.stat().st_size > MAX_READ_BYTES:
            return ''
        result = attachments.read(path.name, path.read_bytes())
    except (OSError, attachments.AttachmentError):
        return ''
    text = re.sub(r'\s+', ' ', result.get('text') or '').strip()
    return text[:SUMMARY_CHARS]


def index_project(files_dir: Path | None, front_id: int, query: str = '') -> dict:
    name = PROJECTS.get(front_id, '')
    folder = project_dir(files_dir, front_id) if files_dir else None
    files = []
    if folder and folder.is_dir():
        paths = sorted((p for p in folder.rglob('*') if p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        needle = query.strip().lower()
        for path in paths[:MAX_FILES]:
            if path.name == 'LEIA-ME.txt' and path.parent == root(files_dir):
                continue
            stat = path.stat()
            item = {
                'name': path.name,
                'relative_path': str(path.relative_to(folder)),
                'type': path.suffix.lower().lstrip('.') or 'arquivo',
                'size': stat.st_size,
                'modified_at': datetime.fromtimestamp(
                    stat.st_mtime, timezone.utc).isoformat(),
                'summary': _summary(path),
            }
            if needle and needle not in (
                    f"{item['relative_path']} {item['summary']}".lower()):
                continue
            files.append(item)
    return {'front_id': front_id, 'project': name,
            'folder': str(folder) if folder else None,
            'exists': bool(folder and folder.is_dir()),
            'files': files, 'count': len(files)}


def profile(db: Session, front_id: int) -> str:
    row = db.get(Setting, f'knowledge:profile:{front_id}')
    return row.value if row else ''


def save_profile(db: Session, front_id: int, text: str) -> str:
    if front_id not in PROJECTS:
        raise KnowledgeError('Projeto desconhecido.')
    value = text.strip()[:4000]
    db.merge(Setting(key=f'knowledge:profile:{front_id}', value=value))
    db.commit()
    return value


def generated_profile(index: dict) -> str:
    """Resumo automático a partir dos nomes/resumos locais (editável depois)."""
    if not index['files']:
        return ''
    lines = [f"{index['project']}: {index['count']} arquivo(s) na base."]
    for item in index['files'][:8]:
        detail = f" — {item['summary']}" if item['summary'] else ''
        lines.append(f"- {item['relative_path']}{detail}"[:320])
    return '\n'.join(lines)[:4000]


def overview(db: Session, files_dir: Path | None, query: str = '') -> dict:
    projects = []
    for front_id, name in PROJECTS.items():
        index = index_project(files_dir, front_id, query)
        saved = profile(db, front_id)
        projects.append({**index, 'profile': saved,
                         'generated_profile': generated_profile(index)})
    base = root(files_dir)
    return {'root': str(base) if base else None,
            'exists': bool(base and base.is_dir()),
            'projects': projects}


def context_for_emerson(db: Session, files_dir: Path | None,
                        limit: int = 4000) -> str:
    """Só perfil + metadados/resumos curtos. Nunca arquivo inteiro."""
    parts = []
    for front_id, name in PROJECTS.items():
        saved = profile(db, front_id)
        index = index_project(files_dir, front_id)
        if front_id == 101:
            # Pessoal/saúde: só metadados (nome do arquivo = tipo/data),
            # nunca texto extraído do documento.
            for item in index['files']:
                item['summary'] = ''
        generated = generated_profile(index)
        text = saved or generated
        if text:
            parts.append(f'[{name}]\n{text}')
    return '\n\n'.join(parts)[:limit]
