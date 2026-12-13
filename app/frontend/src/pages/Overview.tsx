import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  CalendarClock,
  CircleCheck,
  CircleDashed,
  Globe,
  Mail,
  Workflow,
} from "lucide-react";
import { demoConnected, today } from "../demo";
import {
  awaitingMail,
  buildPriorities,
  groupLabels,
  groupOrder,
  PriorityItem,
  waitingLabel,
} from "../priorities";
import { api, type AgendaEvent, type ConnectedProject } from "../api";
import type { Monitor } from "../store";
import { Agenda, agendaFrontLabel } from "./Agenda";
import { demoAgendaSettings } from "../demo";
import { EmersonDecisions, EmersonHome, useEmerson } from "./Emerson";
import { Site, useSites } from "./Sites";
import { Avatar, Empty, frontLabel, Panel, sample } from "../ui";

const channelLabel = (channel: string) =>
  channel === "manual" ? "criada por você" : channel;

function ItemActions({ item, m }: { item: PriorityItem; m: Monitor }) {
  const { ref } = item;
  if (ref.type === "email")
    return (
      <>
        {ref.suggestion ? (
          <button
            className="primary sm"
            onClick={() => void m.acceptSuggestion(ref.suggestion!)}
          >
            Criar demanda
          </button>
        ) : (
          <button className="sm" onClick={() => m.emailToDemand(ref.email)}>
            Revisar e criar
          </button>
        )}
        <button className="ghost sm" onClick={() => m.setPage("E-mails")}>
          Abrir e-mail
        </button>
      </>
    );
  if (ref.type === "suggestion")
    return (
      <>
        <button
          className="primary sm"
          onClick={() => void m.acceptSuggestion(ref.suggestion)}
        >
          Criar demanda
        </button>
        <button
          className="ghost sm"
          onClick={() => void m.dismissSuggestion(ref.suggestion)}
        >
          Descartar
        </button>
      </>
    );
  if (ref.type === "demand")
    return (
      <button className="sm" onClick={() => m.setDetail(ref.demand)}>
        Abrir demanda
      </button>
    );
  if (ref.type === "site")
    return (
      <button className="sm" onClick={() => m.setPage("Sites")}>
        Ver site
      </button>
    );
  return (
    <button className="sm" onClick={() => m.setPage("Configurações")}>
      Corrigir
    </button>
  );
}

function PriorityCenter({ m, sites }: { m: Monitor; sites: Site[] }) {
  const now = Date.now();
  const items = buildPriorities({
    demands: m.visible,
    emails: m.inbox,
    suggestions: m.suggested,
    accounts: m.accounts,
    sites: m.preview ? [] : sites,
    front: m.front,
    today: today(),
    now,
  });
  const waiting = awaitingMail(m.inbox).length;
  const dueNow = items.some((i) => i.group === "hoje");
  return (
    <Panel
      title="Central de prioridades"
      action={
        <button className="ghost sm" onClick={() => m.setPage("Demandas")}>
          Ver demandas
          <ArrowUpRight size={16} />
        </button>
      }
    >
      {items.length ? (
        groupOrder.map((group) => {
          const rows = items.filter((i) => i.group === group);
          if (!rows.length) return null;
          return (
            <section
              className="priority-group"
              key={group}
              aria-label={groupLabels[group]}
            >
              <h3>
                {groupLabels[group]}{" "}
                <span className="badge">{rows.length}</span>
              </h3>
              {rows.map((item) => (
                <div className="row" key={item.key}>
                  <span className="row-body">
                    <strong className="truncate">{item.title}</strong>
                    <small className="truncate">
                      {frontLabel(item.front_id)} · {channelLabel(item.channel)}
                      {item.since && ` · ${waitingLabel(item.since, now)}`}
                      {item.reason && ` · ${item.reason}`}
                    </small>
                  </span>
                  <ItemActions item={item} m={m} />
                </div>
              ))}
            </section>
          );
        })
      ) : (
        <Empty icon={CircleCheck} text="Nada pede a sua atenção agora." />
      )}
      {!dueNow && (m.open.length > 0 || waiting > 0) && (
        <p className="priority-note">
          Nenhuma demanda vence hoje. Você ainda tem {m.open.length}{" "}
          {m.open.length === 1 ? "demanda aberta" : "demandas abertas"} e{" "}
          {waiting} {waiting === 1 ? "e-mail esperando" : "e-mails esperando"}{" "}
          sua decisão.
        </p>
      )}
    </Panel>
  );
}

function FirstSteps({ m }: { m: Monitor }) {
  const model =
    !!m.ollama?.available && m.ollama.models.includes(m.settings.model);
  const steps = [
    {
      done: !!m.storage?.files_dir,
      title: "Pasta de arquivos",
      text: m.storage?.files_dir
        ? m.storage.files_dir
        : "Escolha onde ficam backups e arquivos, de preferência no OneDrive.",
      action: "Escolher pasta",
    },
    {
      done: m.accounts.length > 0,
      title: "Contas de e-mail",
      text: m.accounts.length
        ? `${m.accounts.length} conta(s) em leitura.`
        : "Conecte as caixas das suas frentes. O Monitor só lê, nunca altera.",
      action: "Conectar conta",
    },
    {
      done: model,
      title: "IA local",
      text: model
        ? "Ollama e modelo prontos."
        : m.ollama?.available
          ? "O modelo escolhido ainda não foi baixado."
          : "Ollama não detectado. Sem ele, as regras fazem a triagem.",
      action: "Configurar IA",
    },
  ];
  if (steps.every((step) => step.done)) return null;
  return (
    <Panel
      title="Primeiros passos"
      action={
        <span className="badge">
          {steps.filter((step) => step.done).length} de 3
        </span>
      }
    >
      <div className="steps">
        {steps.map((step) => (
          <div className={`step ${step.done ? "done" : ""}`} key={step.title}>
            {step.done ? <CircleCheck size={20} /> : <CircleDashed size={20} />}
            <h3>{step.title}</h3>
            <p className={step.done ? "truncate" : ""}>{step.text}</p>
            {!step.done && (
              <button
                className="link"
                onClick={() => m.setPage("Configurações")}
              >
                {step.action}
              </button>
            )}
          </div>
        ))}
      </div>
    </Panel>
  );
}

function relativeWhen(iso: string): string {
  const start = new Date(iso);
  const minutes = Math.round((start.getTime() - Date.now()) / 60000);
  const time = start.toLocaleTimeString("pt-BR", {
    hour: "2-digit",
    minute: "2-digit",
  });
  if (minutes <= 0) return `agora · começou às ${time}`;
  if (minutes < 60) return `em ${minutes} min · ${time}`;
  const sameDay = start.toDateString() === new Date().toDateString();
  const tomorrow = new Date(Date.now() + 86400000).toDateString();
  if (sameDay) return `hoje às ${time} · em ${Math.floor(minutes / 60)}h${String(minutes % 60).padStart(2, "0")}`;
  if (start.toDateString() === tomorrow) return `amanhã às ${time}`;
  return `${start.toLocaleDateString("pt-BR", { weekday: "short", day: "numeric", month: "short" })} às ${time}`;
}

export function Overview({ m }: { m: Monitor }) {
  const { sites } = useSites(m);
  const emerson = useEmerson(m);
  const [nextEvent, setNextEvent] = useState<AgendaEvent | null>(null);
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
    <div className="home">
      <header className="home-hero">
        <div className="home-greeting">
          <span className="eyebrow">{dateLabel}</span>
          <h2>
            {greeting}, {firstName}.
          </h2>
          <p>
            {m.open.length} {m.open.length === 1 ? "demanda aberta" : "demandas abertas"}
            {m.dueToday.length > 0 &&
              ` · ${m.dueToday.length} para hoje ou em atraso`}
            {" · "}sua agenda é o centro do dia.
          </p>
        </div>
        <div className="next-event" aria-label="Próximo compromisso">
          <span className="eyebrow">
            <CalendarClock size={13} aria-hidden /> Próximo compromisso
          </span>
          {nextEvent ? (
            <>
              <strong>{nextEvent.title}</strong>
              <small>
                {relativeWhen(nextEvent.starts_at)}
                {nextEvent.source === "google"
                  ? " · Google Agenda"
                  : nextEvent.front_id
                    ? ` · ${agendaFrontLabel(nextEvent.front_id, demoAgendaSettings)}`
                    : ""}
                {nextEvent.location ? ` · ${nextEvent.location}` : ""}
              </small>
            </>
          ) : (
            <>
              <strong>Nada agendado por agora</strong>
              <small>
                Clique num horário vazio da agenda para criar o próximo
                compromisso.
              </small>
            </>
          )}
          <a className="link" href="#agenda">
            Ver na agenda
          </a>
        </div>
      </header>
      {m.connected && !m.preview && <FirstSteps m={m} />}
      <EmersonHome m={m} emerson={emerson} />
      <EmersonDecisions m={m} emerson={emerson} />
      <div id="agenda" className="home-agenda">
        <Agenda m={m} onNextEvent={setNextEvent} variant="home" />
      </div>
      <ProjectsPanel m={m} sites={sites} />
      <PriorityCenter m={m} sites={sites} />
      <p className="footnote">
        <span className="dot" /> Seus dados ficam neste computador. Só os
        resumos sinalizados e suas perguntas ao Emerson passam pelo seu relay
        no VPS.
      </p>
    </div>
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
