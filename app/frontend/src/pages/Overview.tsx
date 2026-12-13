import { useCallback, useEffect, useState } from "react";
import { Activity, ArrowUpRight } from "lucide-react";
import { demoConnected } from "../demo";
import {
  api,
  type ConnectedProject,
  type Demand,
  type DemandFeedbackVerdict,
} from "../api";
import type { Monitor } from "../store";
import { Agenda } from "./Agenda";
import { EmersonDecisions, EmersonHome, useEmerson } from "./Emerson";
import { Site } from "./Sites";
import { Avatar, Empty, frontLabel, Panel, sample } from "../ui";

/**
 * Visão geral seca (dashboard de controle): quatro blocos e nada mais.
 * 1) Status dos projetos · 2) Emerson e suas prioridades/decisões ·
 * 3) Agenda (mês + próximos) · 4) Demandas automáticas com feedback.
 * O detalhe de projetos conectados e a antiga central de prioridades
 * saíram daqui: prioridades são do Emerson, detalhe fica em Configurações.
 */
export function Overview({ m }: { m: Monitor }) {
  const emerson = useEmerson(m);
  const now = new Date();
  const greeting =
    now.getHours() < 12
      ? "Bom dia"
      : now.getHours() < 18
        ? "Boa tarde"
        : "Boa noite";
  const firstName = (m.prefs.name || "Marcos").split(" ")[0];
  const rawDate = now.toLocaleDateString("pt-BR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
  const dateLabel = rawDate.charAt(0).toUpperCase() + rawDate.slice(1);
  return (
    <div className="home dry">
      <header className="home-hero dry">
        <div className="home-greeting">
          <span className="eyebrow">{dateLabel}</span>
          <h2>
            {greeting}, {firstName}.
          </h2>
          <p>
            {m.open.length}{" "}
            {m.open.length === 1 ? "demanda aberta" : "demandas abertas"}
            {m.dueToday.length > 0 &&
              ` · ${m.dueToday.length} para hoje ou em atraso`}
          </p>
        </div>
      </header>
      <StatusStrip m={m} />
      <EmersonHome m={m} emerson={emerson} />
      <EmersonDecisions m={m} emerson={emerson} />
      <div id="agenda" className="home-agenda">
        <Agenda m={m} variant="home" />
      </div>
      <AutoDemands m={m} />
    </div>
  );
}

const statusWord: Record<string, string> = {
  ok: "ok",
  erro: "atenção",
  sem_verificacao: "sem verificação",
  nao_conectado: "não conectado",
  pausado: "pausado",
};

/** Faixa compacta de saúde: um chip por projeto, detalhe em Configurações. */
export function StatusStrip({ m }: { m: Monitor }) {
  const [projects, setProjects] = useState<ConnectedProject[]>(
    m.preview ? demoConnected : [],
  );
  useEffect(() => {
    if (m.preview) {
      setProjects(demoConnected);
      return;
    }
    if (!m.connected) return;
    api<{ projects: ConnectedProject[] }>("/connected")
      .then((data) => setProjects(data.projects))
      .catch(() => {});
  }, [m.connected, m.preview]);
  if (!projects.length) return null;
  const attention = projects.filter((p) => p.status === "erro").length;
  return (
    <section className="status-strip" aria-label="Status dos projetos">
      <span className="status-strip-label">
        Status{attention ? ` · ${attention} pedindo atenção` : " · tudo ok"}
      </span>
      <div className="status-chips">
        {projects.map((project) => {
          const lastSync = project.services
            .map((s) => s.last_sync)
            .filter(Boolean)
            .sort()
            .at(-1);
          return (
            <button
              key={project.front_id}
              className={`status-chip status-${project.status}`}
              title={`${project.project}: ${statusWord[project.status] ?? project.status}${lastSync ? ` · última sincronização ${new Date(lastSync).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}` : ""}`}
              onClick={() => m.setPage("Configurações")}
            >
              <span
                className={`dot${project.status === "ok" ? "" : project.status === "erro" ? " danger" : " off"}`}
                aria-hidden
              />
              {project.project}
              <small>{statusWord[project.status] ?? project.status}</small>
            </button>
          );
        })}
      </div>
    </section>
  );
}

const originLabel: Record<string, string> = {
  email: "e-mail",
  emerson: "Emerson",
  formulario: "formulário",
  instagram: "Instagram",
  whatsapp: "WhatsApp",
  crm: "CRM",
  agenda: "agenda",
  manual: "manual",
};

const feedbackButtons: { verdict: DemandFeedbackVerdict; label: string }[] = [
  { verdict: "urgente", label: "Urgente" },
  { verdict: "nao_urgente", label: "Não é urgente" },
  { verdict: "nao_demanda", label: "Não é demanda" },
  { verdict: "nao_replicar", label: "Não replicar assim" },
];

/**
 * Demandas que nasceram sozinhas (triagem de e-mail, preparação da agenda, Emerson, CRM futuro).
 * O feedback em cada uma ensina a triagem a não replicar o que não serve.
 */
export function AutoDemands({ m }: { m: Monitor }) {
  const [done, setDone] = useState<Record<number, string>>({});
  const rows = m.demands
    .filter(
      (d) =>
        (!m.front || d.front_id === m.front) &&
        !["ganho", "perdido"].includes(d.stage) &&
        (d.created_by === "triagem" ||
          ["email", "emerson", "crm", "agenda"].includes(d.origin_kind ?? "")),
    )
    .slice(0, 5);
  async function feedback(demand: Demand, verdict: DemandFeedbackVerdict) {
    if (m.preview) {
      setDone((old) => ({ ...old, [demand.id]: verdict }));
      m.setNotice("Feedback registrado (demonstração).");
      return;
    }
    try {
      await api(`/demands/${demand.id}/feedback`, "POST", { verdict });
      setDone((old) => ({ ...old, [demand.id]: verdict }));
      m.setNotice(
        verdict === "nao_demanda" || verdict === "nao_replicar"
          ? "Anotado: demandas assim não nascem mais sozinhas."
          : "Feedback salvo. A triagem aprende com ele.",
      );
      await m.refreshDemands();
    } catch (e) {
      m.fail(e);
    }
  }
  return (
    <Panel
      title="Demandas automáticas"
      action={
        <button className="ghost sm" onClick={() => m.setPage("Demandas")}>
          Ver demandas
          <ArrowUpRight size={16} />
        </button>
      }
    >
      {rows.length ? (
        rows.map((demand) => (
          <div className="row auto-demand" key={demand.id}>
            <span className="row-body">
              <button className="link strong" onClick={() => m.setDetail(demand)}>
                {demand.title}
              </button>
              <small className="truncate">
                {frontLabel(demand.front_id)} · via{" "}
                {originLabel[demand.origin_kind ?? demand.channel] ??
                  demand.channel}
                {demand.contact ? ` · ${demand.contact}` : ""}
                {demand.priority === "alta" ? " · urgente" : ""}
                {done[demand.id] || demand.feedback
                  ? ` · feedback: ${feedbackButtons.find((b) => b.verdict === (done[demand.id] || demand.feedback))?.label ?? ""}`
                  : ""}
              </small>
            </span>
            <span className="feedback-buttons" aria-label={`Feedback: ${demand.title}`}>
              {feedbackButtons.map(({ verdict, label }) => (
                <button
                  key={verdict}
                  className="ghost sm"
                  aria-pressed={(done[demand.id] || demand.feedback) === verdict}
                  onClick={() => void feedback(demand, verdict)}
                >
                  {label}
                </button>
              ))}
            </span>
          </div>
        ))
      ) : (
        <Empty
          icon={Activity}
          text="Nenhuma demanda automática aberta. E-mails que pedem ação viram demanda sozinhos; o resto sai como lido."
        />
      )}
    </Panel>
  );
}

/** Projetos conectados no mesmo padrão: e-mail, site, agenda, base. */
const serviceStatusLabel: Record<string, string> = {
  ok: "Sincronizado",
  erro: "Com erro",
  sem_verificacao: "Sem verificação ainda",
  nao_conectado: "Não conectado",
  pausado: "Pausado",
};

export function ProjectsPanel({ m, sites }: { m: Monitor; sites: Site[] }) {
  const [projects, setProjects] = useState<ConnectedProject[]>(
    m.preview ? demoConnected : [],
  );
  const [working, setWorking] = useState("");
  const refresh = useCallback(async () => {
    if (m.preview) {
      setProjects(demoConnected);
      return;
    }
    if (!m.connected) return;
    try {
      const data = await api<{ projects: ConnectedProject[] }>("/connected");
      setProjects(data.projects);
    } catch {
      /* mantém a última visão conhecida */
    }
  }, [m.connected, m.preview]);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  async function run(action: string, ref: number | null) {
    setWorking(`${action}:${ref ?? ""}`);
    try {
      if (action === "sync_email") await api("/emails/sync", "POST");
      else if (action === "check_site" && ref)
        await api(`/sites/${ref}/check`, "POST");
      else if (action === "sync_calendar") await api("/calendar/sync", "POST");
      else if (action === "sync_relay") await api("/relay/sync", "POST");
      m.setNotice("Sincronização concluída.");
      await refresh();
      void m.refreshInbox().catch(() => {});
    } catch (e) {
      m.fail(e);
    } finally {
      setWorking("");
    }
  }
  const visibleProjects = projects.filter(
    (project) => !m.front || project.front_id === m.front || project.front_id === 101,
  );
  return (
    <Panel
      title="Seus projetos conectados"
      action={
        m.preview ? (
          sample
        ) : (
          <button className="ghost sm" onClick={() => void refresh()}>
            Atualizar visão
          </button>
        )
      }
    >
      <div className="connected-grid">
        {visibleProjects.map((project) => (
          <section
            key={project.front_id}
            className="connected-project"
            aria-label={`Projeto ${project.project}`}
          >
            <header>
              <strong>{project.project}</strong>
              <span
                className={`badge${project.status === "erro" ? " danger" : project.status === "ok" ? " success" : ""}`}
              >
                {serviceStatusLabel[project.status] ?? project.status}
              </span>
            </header>
            {project.services.map((service, index) => (
              <div className="connected-service" key={`${service.kind}-${index}`}>
                <span
                  className={`dot${service.status === "ok" ? "" : service.status === "erro" ? " danger" : " off"}`}
                  aria-hidden
                />
                <span className="row-body">
                  <strong className="truncate">
                    {service.label} · {service.name}
                  </strong>
                  <small className="truncate">
                    {serviceStatusLabel[service.status] ?? service.status}
                    {service.last_sync
                      ? ` · ${new Date(service.last_sync).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}`
                      : " · sem verificação ainda"}
                    {service.detail ? ` · ${service.detail}` : ""}
                  </small>
                  {service.error && (
                    <small className="connected-error">{service.error}</small>
                  )}
                </span>
                {["sync_email", "check_site", "sync_calendar", "sync_relay"].includes(
                  service.action,
                ) && !m.preview ? (
                  <button
                    className="ghost sm"
                    disabled={working === `${service.action}:${service.ref ?? ""}`}
                    onClick={() => void run(service.action, service.ref)}
                  >
                    {service.action === "check_site" ? "Verificar" : "Sincronizar"}
                  </button>
                ) : service.action === "open_files" ? (
                  <button className="ghost sm" onClick={() => m.setPage("Arquivos")}>
                    Arquivos
                  </button>
                ) : service.action === "open_sites" ? (
                  <button className="ghost sm" onClick={() => m.setPage("Sites")}>
                    Conectar
                  </button>
                ) : service.action === "open_social" ? (
                  <button className="ghost sm" onClick={() => m.setPage("Redes sociais")}>
                    Abrir
                  </button>
                ) : service.action === "open_settings" ? (
                  <button className="ghost sm" onClick={() => m.setPage("Configurações")}>
                    Conectar
                  </button>
                ) : null}
              </div>
            ))}
          </section>
        ))}
      </div>
      <p className="connected-note">
        Mesmo padrão para e-mail, site, agenda e base de conhecimento de cada
        projeto. A conta do Google Agenda conectada fica como está; os
        compromissos dela aparecem na agenda acima.
      </p>
    </Panel>
  );
}

export function SocialTable({ m }: { m: Monitor }) {
  const profiles = m.social.filter((p) => !m.front || p.front_id === m.front);
  if (!profiles.length)
    return (
      <Empty
        icon={Activity}
        text="Conecte seus perfis do Chrome na tela Redes sociais para acompanhar seguidores e posts."
      >
        <button className="sm" onClick={() => m.setPage("Redes sociais")}>
          Conectar perfil
        </button>
      </Empty>
    );
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Perfil</th>
            <th>Seguidores</th>
            <th>Variação 7 dias</th>
            <th>Posts 7 dias</th>
            <th>Stories 7 dias</th>
          </tr>
        </thead>
        <tbody>
          {profiles.map((p) => (
            <tr key={p.id}>
              <td>
                <Avatar src={p.avatar} name={p.name || p.username} />
                <strong>@{p.username}</strong>
              </td>
              <td>{p.followers?.toLocaleString("pt-BR") ?? "—"}</td>
              <td>
                {p.followers_change === null
                  ? "—"
                  : `${p.followers_change > 0 ? "+" : ""}${p.followers_change.toLocaleString("pt-BR")}`}
              </td>
              <td>{p.posts_week ?? "—"}</td>
              <td>{p.stories_week ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
