"""Visão padronizada de sincronização por projeto/frente.

Cada projeto (Rocha Comercial, Nextlink, Carteira Pronta, WebQ, Pessoal)
lista os mesmos tipos de serviço, sempre com status, última
sincronização/verificação e erro quando o backend sabe. Onde não há
dado, o status é 'sem_verificacao' ("sem verificação ainda") — nunca
um status inventado.
"""
from pathlib import Path

from sqlmodel import Session, select

from . import forms, gcal, knowledge
from .models import (EmailAccount, FRONTS, Site, SiteCheck, SocialProfile,
                     as_utc)

PROJECT_ORDER = [1, 2, 3, 4, 101]


def _service(kind, label, name, status, detail='', last_sync=None,
             error='', action='', ref=None):
    return {'kind': kind, 'label': label, 'name': name, 'status': status,
            'detail': detail, 'last_sync': last_sync, 'error': error,
            'action': action, 'ref': ref}


def _mail_status(account):
    if account.status == 'erro':
        return 'erro'
    if account.status == 'ok' or account.last_sync:
        return 'ok'
    return 'sem_verificacao'


def overview(db: Session, vault, files_dir: Path | None) -> dict:
    accounts = db.exec(select(EmailAccount)).all()
    sites = db.exec(select(Site)).all()
    social = db.exec(select(SocialProfile)).all()
    calendar = gcal.status(db, vault)
    relay = forms.config(db, vault)
    projects = []
    for front_id in PROJECT_ORDER:
        name = FRONTS.get(front_id, 'Pessoal')
        services = []
        front_accounts = [a for a in accounts if a.front_id == front_id]
        if front_accounts:
            for account in front_accounts:
                services.append(_service(
                    'email', 'E-mail', account.address,
                    _mail_status(account),
                    detail='Caixa somente leitura (IMAP)',
                    last_sync=as_utc(account.last_sync),
                    error=account.status_detail if account.status == 'erro' else '',
                    action='sync_email', ref=account.id))
        elif front_id != 101:
            services.append(_service(
                'email', 'E-mail', 'Nenhuma conta conectada',
                'nao_conectado', action='open_settings'))
        front_sites = [s for s in sites if s.front_id == front_id]
        if front_sites:
            for site in front_sites:
                latest = db.exec(select(SiteCheck).where(
                    SiteCheck.site_id == site.id).order_by(
                    SiteCheck.id.desc())).first()
                if not site.enabled:
                    status = 'pausado'
                elif latest is None:
                    status = 'sem_verificacao'
                else:
                    status = 'ok' if latest.ok else 'erro'
                services.append(_service(
                    'site', 'Site', site.name, status, detail=site.url,
                    last_sync=as_utc(latest.checked_at) if latest else None,
                    error='' if not latest or latest.ok else latest.detail,
                    action='check_site', ref=site.id))
        elif front_id != 101:
            services.append(_service(
                'site', 'Site', 'Nenhum site monitorado', 'nao_conectado',
                action='open_sites'))
        for profile in [p for p in social if p.front_id == front_id]:
            status = ('erro' if profile.status == 'erro'
                      else 'ok' if profile.last_sync else 'sem_verificacao')
            services.append(_service(
                'social', 'Instagram', f'@{profile.username}', status,
                last_sync=as_utc(profile.last_sync),
                error=profile.status_detail if profile.status == 'erro' else '',
                action='open_social'))
        if front_id == 101:
            if calendar['connected']:
                error = calendar['read_error'] or calendar['error']
                services.append(_service(
                    'agenda', 'Google Agenda',
                    calendar['email'] or 'Conta conectada',
                    'erro' if error else 'ok',
                    detail=(f"{calendar['read_events']} compromisso(s) lidos; "
                            'a conta conectada fica como está'),
                    last_sync=calendar['read_last_sync'] or calendar['last_sync'],
                    error=error, action='sync_calendar'))
            else:
                services.append(_service(
                    'agenda', 'Google Agenda', 'Não conectada',
                    'nao_conectado', action='open_settings'))
            services.append(_service(
                'relay', 'Relay (formulários e Emerson)',
                relay['url'] or 'Não configurado',
                ('erro' if 'falha' in relay['status'].lower()
                 else 'ok' if relay['url'] and relay['last_sync']
                 else 'sem_verificacao' if relay['url'] else 'nao_conectado'),
                detail=relay['status'], last_sync=relay['last_sync'] or None,
                error=relay['status'] if 'falha' in relay['status'].lower() else '',
                action='sync_relay'))
        index = knowledge.index_project(files_dir, front_id)
        services.append(_service(
            'knowledge', 'Base de conhecimento',
            index['folder'] or 'Pasta do Monitor não escolhida',
            'ok' if index['exists'] else 'nao_conectado',
            detail=(f"{index['count']} arquivo(s) indexados"
                    if index['exists'] else 'Crie as pastas na tela Arquivos'),
            action='open_files'))
        worst = ('erro' if any(s['status'] == 'erro' for s in services)
                 else 'ok' if any(s['status'] == 'ok' for s in services)
                 else 'sem_verificacao')
        projects.append({'front_id': front_id, 'project': name,
                         'status': worst, 'services': services})
    return {'projects': projects}
