"""Leads/CRM da Rocha Comercial — base preparada, nenhum envio ativo.

Em janeiro o Emerson ganha um chip/aparelho próprio como funcionário da
Rocha Comercial, junto do agente Rocha, para contatar leads das marcas
representadas. Nesta versão: pipeline, dispositivos com limite diário de
mensagens novas (30-40, padrão 35), histórico manual, modelos com
aprovação do Marcos, opt-out respeitado e métricas. Registrar um contato
novo é manual e o sistema bloqueia (suave) ao atingir o limite do dia.
"""
from datetime import date, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .models import (Demand, Lead, LeadDevice, LeadMessage, LeadTemplate,
                     as_utc, now)

STAGES = ('novo', 'contatado', 'respondeu', 'qualificado', 'orcamento',
          'aguardando_retorno', 'cliente', 'nao_contatar')
OWNERS = ('emerson', 'agente_rocha', 'marcos')
BRANDS = ('Inebrás', 'Uniweld', 'VONDER', 'Dismatal', 'Outra')
RULES = [
    'Sem spam: mensagem personalizada, com motivo real de contato.',
    'Limite de 30-40 mensagens novas por dia por dispositivo.',
    'Parar ao primeiro "não" e marcar Não contatar (opt-out).',
    'Modelo de abordagem só depois de aprovado pelo Marcos.',
    'Foco em relacionamento e vantagens para o cliente, não em pressão.',
]


class LeadInput(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    contact: str = Field(default='', max_length=200)
    phone: str = Field(default='', max_length=40)
    origin: str = Field(default='manual', max_length=40)
    brand: str = Field(default='', max_length=80)
    stage: str = 'novo'
    owner: str = 'emerson'
    next_action: str = Field(default='', max_length=500)
    due: date | None = None


class DeviceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=40)
    agent: str = 'emerson'
    status: str = 'aguardando_chip'
    daily_limit: int = Field(default=35, ge=30, le=40)


class MessageInput(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    direction: str = 'nota'
    device_id: int | None = None
    is_new_contact: bool = False


class TemplateInput(BaseModel):
    brand: str = Field(default='', max_length=80)
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=4000)


def _out(item):
    values = item.model_dump()
    for key in ('created_at', 'updated_at'):
        if key in values and values[key]:
            values[key] = as_utc(values[key])
    if values.get('due'):
        values['due'] = values['due'].isoformat()
    return values


def new_contacts_today(db: Session, device_id: int, today=None) -> int:
    today = today or date.today()
    start = as_utc(now()).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = db.exec(select(LeadMessage).where(
        LeadMessage.device_id == device_id,
        LeadMessage.is_new_contact == True)).all()  # noqa: E712
    return sum(1 for row in rows
               if as_utc(row.created_at).date() == today)


def router(engine, session, demo):
    api = APIRouter()

    @api.get('/leads')
    def list_leads(db: Session = Depends(session)):
        leads = db.exec(select(Lead).order_by(Lead.id.desc())).all()
        devices = db.exec(select(LeadDevice)).all()
        templates = db.exec(select(LeadTemplate)
                            .order_by(LeadTemplate.id.desc())).all()
        by_stage = {stage: 0 for stage in STAGES}
        for lead in leads:
            by_stage[lead.stage] = by_stage.get(lead.stage, 0) + 1
        budgets = db.exec(select(Demand).where(Demand.stage.in_(
            ('preparar_proposta', 'proposta_enviada',
             'aguardando_retorno')))).all()
        return {
            'active_sending': False,
            'status': 'aguardando chip/aparelhos — nenhum envio ativo',
            'stages': list(STAGES), 'owners': list(OWNERS),
            'brands': list(BRANDS), 'rules': RULES,
            'leads': [_out(lead) for lead in leads],
            'devices': [{**_out(device),
                         'new_today': new_contacts_today(db, device.id)}
                        for device in devices],
            'templates': [_out(t) for t in templates],
            'metrics': {
                'by_stage': by_stage,
                'replies': by_stage.get('respondeu', 0)
                + by_stage.get('qualificado', 0),
                'budget_demands': len(budgets),
                'waiting_return': len([d for d in budgets
                                       if d.stage == 'aguardando_retorno']),
            },
        }

    @api.post('/leads', status_code=201)
    def create_lead(payload: LeadInput, db: Session = Depends(session)):
        if payload.stage not in STAGES or payload.owner not in OWNERS:
            raise HTTPException(422, 'Etapa ou responsável desconhecido.')
        lead = Lead(**payload.model_dump(),
                    opt_out=payload.stage == 'nao_contatar')
        db.add(lead)
        db.commit()
        db.refresh(lead)
        return _out(lead)

    @api.put('/leads/{identifier}')
    def update_lead(identifier: int, payload: LeadInput,
                    db: Session = Depends(session)):
        lead = db.get(Lead, identifier)
        if not lead:
            raise HTTPException(404, 'Lead não encontrado.')
        if payload.stage not in STAGES or payload.owner not in OWNERS:
            raise HTTPException(422, 'Etapa ou responsável desconhecido.')
        for key, value in payload.model_dump().items():
            setattr(lead, key, value)
        if lead.stage == 'nao_contatar':
            lead.opt_out = True
        lead.updated_at = now()
        db.add(lead)
        db.commit()
        db.refresh(lead)
        return _out(lead)

    @api.post('/leads/{identifier}/opt-out')
    def opt_out(identifier: int, db: Session = Depends(session)):
        lead = db.get(Lead, identifier)
        if not lead:
            raise HTTPException(404, 'Lead não encontrado.')
        lead.opt_out = True
        lead.stage = 'nao_contatar'
        lead.updated_at = now()
        db.add(lead)
        db.commit()
        db.refresh(lead)
        return _out(lead)

    @api.get('/leads/{identifier}/messages')
    def messages(identifier: int, db: Session = Depends(session)):
        if not db.get(Lead, identifier):
            raise HTTPException(404, 'Lead não encontrado.')
        rows = db.exec(select(LeadMessage).where(
            LeadMessage.lead_id == identifier)
            .order_by(LeadMessage.id.desc())).all()
        return [_out(row) for row in rows]

    @api.post('/leads/{identifier}/messages', status_code=201)
    def add_message(identifier: int, payload: MessageInput,
                    db: Session = Depends(session)):
        """Registro manual. Contato novo respeita opt-out e limite diário."""
        lead = db.get(Lead, identifier)
        if not lead:
            raise HTTPException(404, 'Lead não encontrado.')
        if payload.is_new_contact:
            if lead.opt_out or lead.stage == 'nao_contatar':
                raise HTTPException(
                    409, 'Lead em Não contatar (opt-out): contato bloqueado.')
            if payload.device_id:
                device = db.get(LeadDevice, payload.device_id)
                if not device:
                    raise HTTPException(404, 'Dispositivo não encontrado.')
                if device.status == 'pausado':
                    raise HTTPException(409, 'Dispositivo pausado.')
                if new_contacts_today(db, device.id) >= device.daily_limit:
                    raise HTTPException(
                        409, f'Limite diário atingido neste dispositivo '
                             f'({device.daily_limit} mensagens novas). '
                             'Continue amanhã para não arriscar suspensão.')
            if lead.stage == 'novo':
                lead.stage = 'contatado'
                lead.updated_at = now()
                db.add(lead)
        message = LeadMessage(lead_id=lead.id, **payload.model_dump())
        db.add(message)
        db.commit()
        db.refresh(message)
        return _out(message)

    @api.post('/leads/devices', status_code=201)
    def create_device(payload: DeviceInput,
                      db: Session = Depends(session)):
        if payload.agent not in OWNERS:
            raise HTTPException(422, 'Agente desconhecido.')
        if payload.status not in ('aguardando_chip', 'conectado', 'pausado'):
            raise HTTPException(422, 'Status desconhecido.')
        device = LeadDevice(**payload.model_dump())
        db.add(device)
        db.commit()
        db.refresh(device)
        return {**_out(device), 'new_today': 0}

    @api.put('/leads/devices/{identifier}')
    def update_device(identifier: int, payload: DeviceInput,
                      db: Session = Depends(session)):
        device = db.get(LeadDevice, identifier)
        if not device:
            raise HTTPException(404, 'Dispositivo não encontrado.')
        for key, value in payload.model_dump().items():
            setattr(device, key, value)
        db.add(device)
        db.commit()
        db.refresh(device)
        return {**_out(device),
                'new_today': new_contacts_today(db, device.id)}

    @api.post('/leads/templates', status_code=201)
    def create_template(payload: TemplateInput,
                        db: Session = Depends(session)):
        template = LeadTemplate(**payload.model_dump(), approved=False)
        db.add(template)
        db.commit()
        db.refresh(template)
        return _out(template)

    @api.post('/leads/templates/{identifier}/approve')
    def approve_template(identifier: int, approved: bool = True,
                         db: Session = Depends(session)):
        template = db.get(LeadTemplate, identifier)
        if not template:
            raise HTTPException(404, 'Modelo não encontrado.')
        template.approved = approved
        db.add(template)
        db.commit()
        db.refresh(template)
        return _out(template)

    return api
