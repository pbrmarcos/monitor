import { useState } from "react";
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
import { today } from "../demo";
import {
  awaitingMail,
  buildPriorities,
  groupLabels,
  groupOrder,
  mailCounts,
  PriorityItem,
  waitingLabel,
} from "../priorities";
import type { AgendaEvent } from "../api";
import type { Monitor } from "../store";
import { Agenda, agendaFrontLabel } from "./Agenda";
import { demoAgendaSettings } from "../demo";
import { EmersonDecisions, EmersonHome, useEmerson } from "./Emerson";
import { fresh, Site, siteStatus, useSites } from "./Sites";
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
                {nextEvent.front_id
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
        <Agenda m={m} onNextEvent={setNextEvent} />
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

/** Faixa compacta de projetos: sites, e-mails e números do dia. */
export function ProjectsPanel({ m, sites }: { m: Monitor; sites: Site[] }) {
  const selectedSites = sites.filter(
    (s) => s.enabled && (!m.front || s.front_id === m.front),
  );
  const sitesOk = m.preview
    ? 4
    : selectedSites.filter((s) => fresh(s) && s.latest?.ok).length;
  const sitesTotal = m.preview ? 4 : selectedSites.length;
  const hasMail = m.inbox.length > 0 || m.accounts.length > 0;
  const counts = mailCounts(m.inbox);
  const actionable = awaitingMail(m.inbox);
  const followers = m.social.filter((p) => !m.front || p.front_id === m.front);
  const stats = [
    {
      label: "Demandas abertas",
      value: m.open.length,
      caption: `${m.dueToday.length} para hoje ou em atraso`,
      icon: Workflow,
      page: "Demandas" as const,
    },
    {
      label: "E-mails esperando você",
      value: hasMail ? actionable.length : "—",
      caption: hasMail
        ? `${counts.acao + counts.importante} importantes ou de ação`
        : "Nenhuma conta conectada",
      icon: Mail,
      page: "E-mails" as const,
    },
    {
      label: "Sites disponíveis",
      value: sitesTotal ? `${sitesOk} / ${sitesTotal}` : "—",
      caption: m.preview ? "Dados de demonstração" : "Checagens recentes",
      icon: Globe,
      page: "Sites" as const,
    },
    {
      label: "Seguidores no Instagram",
      value: followers.length
        ? followers
            .reduce((sum, p) => sum + (p.followers ?? 0), 0)
            .toLocaleString("pt-BR")
        : "—",
      caption: followers.length
        ? `${followers.length} ${followers.length === 1 ? "perfil conectado" : "perfis conectados"}`
        : "Nenhum perfil conectado",
      icon: Activity,
      page: "Redes sociais" as const,
    },
  ];
  return (
    <Panel
      title="Seus projetos conectados"
      action={m.preview ? sample : undefined}
    >
      <div className="projects-strip">
        <div className="projects-stats">
          {stats.map(({ label, value, caption, icon: Icon, page }) => (
            <button
              key={label}
              className="project-stat"
              onClick={() => m.setPage(page)}
            >
              <span>
                <Icon size={15} aria-hidden /> {label}
              </span>
              <strong>{value}</strong>
              <small>{caption}</small>
            </button>
          ))}
        </div>
        <div className="projects-lists">
          <section aria-label="Sites conectados">
            <div className="split">
              <h3>
                <Globe size={16} aria-hidden /> Sites
              </h3>
              <button className="ghost sm" onClick={() => m.setPage("Sites")}>
                Gerenciar
              </button>
            </div>
            {m.preview ? (
              [1, 2, 3, 4]
                .filter((n) => !m.front || m.front === n)
                .map((n) => (
                  <div className="row compact" key={n}>
                    <span className="row-body">
                      <strong>{frontLabel(n)}</strong>
                      <small>Online · {180 + n * 17} ms</small>
                    </span>
                    <span className="dot" />
                  </div>
                ))
            ) : selectedSites.length ? (
              selectedSites.slice(0, 5).map((site) => (
                <button
                  className="row compact"
                  key={site.id}
                  onClick={() => m.setPage("Sites")}
                >
                  <span className="row-body">
                    <strong className="truncate">{site.name}</strong>
                    <small className="truncate">
                      {frontLabel(site.front_id)} · {siteStatus(site)}
                    </small>
                  </span>
                  <span
                    className={`dot${fresh(site) && site.latest?.ok ? "" : " off"}`}
                  />
                </button>
              ))
            ) : (
              <Empty icon={Globe} text="Nenhum site conectado ainda.">
                <button className="sm" onClick={() => m.setPage("Sites")}>
                  Conectar site
                </button>
              </Empty>
            )}
          </section>
          <section aria-label="Contas de e-mail conectadas">
            <div className="split">
              <h3>
                <Mail size={16} aria-hidden /> Contas de e-mail
              </h3>
              <button
                className="ghost sm"
                onClick={() => m.setPage("Configurações")}
              >
                Conectar outra conta
              </button>
            </div>
            {m.preview ? (
              [1, 2, 3, 4]
                .filter((n) => !m.front || m.front === n)
                .map((n) => (
                  <div className="row compact" key={n}>
                    <span className="row-body">
                      <strong className="truncate">
                        contato@
                        {["rochacomercial", "nextlink", "carteirapronta", "webq"][n - 1]}
                        .example
                      </strong>
                      <small>{frontLabel(n)} · lendo</small>
                    </span>
                    <span className="dot" />
                  </div>
                ))
            ) : m.accounts.length ? (
              m.accounts.slice(0, 5).map((account) => (
                <div className="row compact" key={account.id}>
                  <span className="row-body">
                    <strong className="truncate">{account.address}</strong>
                    <small className="truncate">
                      {frontLabel(account.front_id)} · {account.status}
                    </small>
                  </span>
                </div>
              ))
            ) : (
              <Empty
                icon={Mail}
                text="Nenhuma conta de e-mail conectada. O Monitor só lê as caixas, nunca altera."
              >
                <button
                  className="sm"
                  onClick={() => m.setPage("Configurações")}
                >
                  Conectar conta de e-mail
                </button>
              </Empty>
            )}
          </section>
        </div>
        <button className="panel-foot" onClick={() => m.setPage("Sites")}>
          Ver monitoramento completo
          <ArrowRight size={16} />
        </button>
      </div>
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
