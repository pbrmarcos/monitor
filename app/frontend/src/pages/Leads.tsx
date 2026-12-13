import { useEffect, useState } from "react";
import { api } from "../api";
import type { Monitor } from "../store";
import { Callout, Panel } from "../ui";

type Lead = {
  id: number; company: string; contact: string; phone: string;
  origin: string; brand: string; stage: string; owner: string;
  next_action: string; due: string | null; opt_out: boolean;
};
type Device = {
  id: number; name: string; phone: string; agent: string; status: string;
  daily_limit: number; new_today: number;
};
type Template = {
  id: number; brand: string; title: string; text: string; approved: boolean;
};
type LeadsData = {
  status: string; stages: string[]; owners: string[]; brands: string[];
  rules: string[]; leads: Lead[]; devices: Device[]; templates: Template[];
  metrics: {
    by_stage: Record<string, number>; replies: number;
    budget_demands: number; waiting_return: number;
  };
};

const stageLabel: Record<string, string> = {
  novo: "Novo", contatado: "Contatado", respondeu: "Respondeu",
  qualificado: "Qualificado", orcamento: "Orçamento",
  aguardando_retorno: "Aguardando retorno", cliente: "Cliente",
  nao_contatar: "Não contatar",
};
const ownerLabel: Record<string, string> = {
  emerson: "Emerson", agente_rocha: "Agente Rocha", marcos: "Marcos",
};

const demoData: LeadsData = {
  status: "aguardando chip/aparelhos — nenhum envio ativo",
  stages: Object.keys(stageLabel),
  owners: ["emerson", "agente_rocha", "marcos"],
  brands: ["Inebrás", "Uniweld", "VONDER", "Dismatal", "Outra"],
  rules: [
    "Sem spam: mensagem personalizada, com motivo real de contato.",
    "Limite de 30-40 mensagens novas por dia por dispositivo.",
    "Parar ao primeiro \"não\" e marcar Não contatar (opt-out).",
    "Modelo de abordagem só depois de aprovado pelo Marcos.",
  ],
  leads: [
    {
      id: 1, company: "Indústria Exemplo", contact: "Comprador",
      phone: "", origin: "manual", brand: "Inebrás", stage: "novo",
      owner: "emerson", next_action: "Primeiro contato em janeiro",
      due: null, opt_out: false,
    },
  ],
  devices: [
    {
      id: 1, name: "Celular do Emerson", phone: "", agent: "emerson",
      status: "aguardando_chip", daily_limit: 35, new_today: 0,
    },
    {
      id: 2, name: "Celular do agente Rocha", phone: "",
      agent: "agente_rocha", status: "aguardando_chip", daily_limit: 35,
      new_today: 0,
    },
  ],
  templates: [],
  metrics: {
    by_stage: { novo: 1 }, replies: 0, budget_demands: 0, waiting_return: 0,
  },
};

export function Leads({ m }: { m: Monitor }) {
  const [data, setData] = useState<LeadsData | null>(
    m.preview ? demoData : null,
  );
  const [company, setCompany] = useState("");
  const [brand, setBrand] = useState("Inebrás");
  const [error, setError] = useState("");
  const load = () => {
    if (m.preview) return;
    api<LeadsData>("/leads").then(setData).catch((e) => setError(String(e)));
  };
  useEffect(load, [m.preview]);
  if (!data) return <Panel title="Leads · Rocha Comercial"><p>Carregando…</p></Panel>;
  async function act(path: string, method = "POST", body?: unknown) {
    setError("");
    try {
      await api(path, method, body);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erro.");
    }
  }
  return (
    <div className="settings">
      <div className="wide">
        <Callout>
          <strong>{data.status}.</strong> Base preparada para janeiro: o
          Emerson, como funcionário da Rocha Comercial, e o agente Rocha
          vão contatar leads das marcas representadas. Treinamento por
          marca fica na base de conhecimento (Arquivos › Rocha Comercial):
          argumentos, vantagens e objeções que você ensinar.
        </Callout>
      </div>
      {error && <div className="wide"><Callout tone="error">{error}</Callout></div>}
      <Panel title="Pipeline" className="wide">
        <div className="panel-body">
          <p>
            {data.stages.map((s) => `${stageLabel[s]}: ${data.metrics.by_stage[s] ?? 0}`).join(" · ")}
            {" · "}Respostas: {data.metrics.replies} · Orçamentos:{" "}
            {data.metrics.budget_demands} · Aguardando retorno:{" "}
            {data.metrics.waiting_return}
          </p>
          {!m.preview && (
            <form
              className="button-row"
              onSubmit={(e) => {
                e.preventDefault();
                void act("/leads", "POST", { company, brand });
                setCompany("");
              }}
            >
              <input
                aria-label="Empresa do lead"
                placeholder="Empresa"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                required
              />
              <select aria-label="Marca" value={brand}
                onChange={(e) => setBrand(e.target.value)}>
                {data.brands.map((b) => <option key={b}>{b}</option>)}
              </select>
              <button className="primary">Adicionar lead</button>
            </form>
          )}
          {data.leads.map((lead) => (
            <div className="row" key={lead.id}>
              <span className="row-body">
                <strong>{lead.company}</strong>
                <small>
                  {lead.brand} · {ownerLabel[lead.owner]} · origem{" "}
                  {lead.origin}
                  {lead.contact ? ` · ${lead.contact}` : ""}
                  {lead.phone ? ` · ${lead.phone}` : ""}
                  {lead.next_action ? ` · ${lead.next_action}` : ""}
                </small>
              </span>
              <select
                aria-label={`Etapa de ${lead.company}`}
                value={lead.stage}
                disabled={m.preview}
                onChange={(e) =>
                  void act(`/leads/${lead.id}`, "PUT", {
                    ...lead, stage: e.target.value,
                  })
                }
              >
                {data.stages.map((s) => (
                  <option key={s} value={s}>{stageLabel[s]}</option>
                ))}
              </select>
              {!lead.opt_out && !m.preview && (
                <button className="ghost sm"
                  onClick={() => void act(`/leads/${lead.id}/opt-out`)}>
                  Não contatar
                </button>
              )}
            </div>
          ))}
        </div>
      </Panel>
      <Panel title="Dispositivos WhatsApp">
        <div className="panel-body">
          {data.devices.length === 0 && (
            <p>Nenhum aparelho cadastrado ainda — aguardando chip.</p>
          )}
          {data.devices.map((device) => (
            <div className="row" key={device.id}>
              <span className="row-body">
                <strong>{device.name}</strong>
                <small>
                  {ownerLabel[device.agent]} ·{" "}
                  {device.status === "aguardando_chip"
                    ? "aguardando chip"
                    : device.status}
                  {device.phone ? ` · ${device.phone}` : ""} · mensagens
                  novas hoje: {device.new_today}/{device.daily_limit}
                </small>
              </span>
            </div>
          ))}
          <p>
            Limite diário configurável entre 30 e 40 (padrão 35), com
            bloqueio suave ao atingir — para não arriscar suspensão.
          </p>
        </div>
      </Panel>
      <Panel title="Regras de relacionamento">
        <div className="panel-body">
          <ul>
            {data.rules.map((rule) => <li key={rule}>{rule}</li>)}
          </ul>
          <p>
            Modelos de abordagem: {data.templates.length} cadastrado(s),{" "}
            {data.templates.filter((t) => t.approved).length} aprovado(s)
            por você. Nenhum modelo é usado sem aprovação.
          </p>
        </div>
      </Panel>
    </div>
  );
}
