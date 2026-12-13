import { useEffect, useState } from "react";
import {
  Activity,
  Bell,
  CircleAlert,
  Folder,
  Globe,
  LayoutDashboard,
  Mail,
  MessageSquare,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Search,
  Settings,
  Sparkles,
  Workflow,
  X,
} from "lucide-react";
import { api, stages } from "./api";
import { DemandModal, DemandSheet } from "./DemandModal";
import { Demands } from "./pages/Demands";
import { Emails } from "./pages/Emails";
import {
  AssistantHeader,
  AssistantPage,
  Chat,
  useAssistant,
} from "./pages/Assistant";
import { Files } from "./pages/Other";
import { Social } from "./pages/Social";
import { Sites } from "./pages/Sites";
import { Overview } from "./pages/Overview";
import { SettingsPage } from "./pages/SettingsPage";
import { Reminders } from "./pages/Reminders";
import { Emerson } from "./pages/Emerson";
import { NotificationBell, useNotifications } from "./pages/Notifications";
import {
  HistoryEvent,
  isClosed,
  newDemand,
  Page,
  pages,
  useMonitor,
} from "./store";
import { Avatar, Callout, FrontIcon, frontLabel } from "./ui";

export { DemandModal };

const nav: Record<Page, { icon: typeof Mail; title: string; lead: string }> = {
  Lembretes: {
    icon: Bell,
    title: "Seu próximo passo, na hora certa.",
    lead: "Lembretes, avisos e o resumo diário das suas frentes.",
  },
  "Visão geral": {
    icon: LayoutDashboard,
    title: "Tudo sob controle.",
    lead: "Menos ruído. Mais foco no que precisa de você.",
  },
  Demandas: {
    icon: Workflow,
    title: "Cada oportunidade, um próximo passo.",
    lead: "Arraste um cartão para mudar de etapa ou abra para ver os detalhes.",
  },
  "E-mails": {
    icon: Mail,
    title: "Sua caixa de entrada, organizada.",
    lead: "Todas as contas em um só lugar, em modo somente leitura.",
  },
  Sites: {
    icon: Globe,
    title: "Sua presença sempre à vista.",
    lead: "Disponibilidade, SSL e formulários das suas frentes.",
  },
  "Redes sociais": {
    icon: Activity,
    title: "Acompanhe suas conexões.",
    lead: "Seguidores, publicações e comentários dos seus perfis.",
  },
  Arquivos: {
    icon: Folder,
    title: "Tudo no lugar certo.",
    lead: "Backups, exportações e documentos na sua pasta da nuvem.",
  },
  Assistente: {
    icon: MessageSquare,
    title: "Pense junto com seu assistente.",
    lead: "Um espaço para conversar, explorar ideias e tirar dúvidas sobre qualquer assunto com sua IA local.",
  },
  Emerson: {
    icon: Sparkles,
    title: "Seu dia, priorizado pelo Emerson.",
    lead: "Briefing, prioridades e perguntas para o seu agente pessoal.",
  },
  Configurações: {
    icon: Settings,
    title: "Do seu jeito.",
    lead: "Pasta de arquivos, contas, IA local, aparência e atualizações.",
  },
};
const withFronts: Page[] = [
  "Lembretes",
  "Visão geral",
  "Demandas",
  "E-mails",
  "Sites",
  "Redes sociais",
  "Arquivos",
];
const withSearch: Page[] = ["Visão geral", "Demandas", "Arquivos"];

export default function App() {
  const m = useMonitor();
  const [history, setHistory] = useState<HistoryEvent[]>([]);
  const assistant = useAssistant(m);
  const notifications = useNotifications(m);
  const { detail, connected } = m;
  useEffect(() => {
    setHistory([]);
    if (!detail || !connected) return;
    api<HistoryEvent[]>(`/demands/${detail.id}/events`)
      .then(setHistory)
      .catch(() => {});
  }, [detail, connected]);

  // Agenda é o foco da home: o assistente local começa recolhido (sem coluna
  // direita espremendo a agenda) e só abre se o Marcos pedir.
  const [assistantOpen, setAssistantOpen] = useState(() => {
    try {
      return localStorage.getItem("monitor:assistant") === "open";
    } catch {
      return false;
    }
  });
  const toggleAssistant = () =>
    setAssistantOpen((open) => {
      try {
        localStorage.setItem("monitor:assistant", open ? "closed" : "open");
      } catch {
        /* sem armazenamento: o estado vale só nesta sessão */
      }
      return !open;
    });
  const ready = m.connected || m.preview;
  const overview = m.page === "Visão geral" && ready;
  const showAssistant = overview && assistantOpen;
  const current = nav[m.page];
  return (
    <div className={`app ${showAssistant ? "with-assistant" : ""}`}>
      <aside className="sidebar">
        <a
          className="brand"
          href="#"
          onClick={(e) => {
            e.preventDefault();
            m.setPage("Visão geral");
          }}
        >
          <span className="brand-mark" aria-hidden />
          MONITOR
        </a>
        <span className="eyebrow">Espaço de trabalho</span>
        <nav aria-label="Seções">
          {pages.map((label) => {
            const Icon = nav[label].icon;
            const count =
              label === "Demandas"
                ? m.demands.filter((d) => !isClosed(d)).length
                : label === "E-mails"
                  ? m.suggested.length
                  : label === "Lembretes"
                    ? notifications.unread
                    : 0;
            return (
              <button
                key={label}
                aria-label={label}
                aria-current={m.page === label ? "page" : undefined}
                title={label}
                className={m.page === label ? "active" : ""}
                onClick={() => m.setPage(label)}
              >
                <Icon size={18} aria-hidden />
                <span>{label}</span>
                {count > 0 && <span className="nav-count">{count}</span>}
              </button>
            );
          })}
        </nav>
        <div className="sidebar-foot">
          <div>
            <span className={`dot ${m.connected ? "cyan" : "off"}`} />
            {m.connected ? "Backend local conectado" : "Prévia da interface"}
          </div>
          <div>
            <Avatar src={m.prefs.avatar} name={m.prefs.name} />
            <span>
              <strong>{m.prefs.name}</strong>
              {m.prefs.tagline}
            </span>
          </div>
        </div>
      </aside>
      <main className="main">
        <div className="content">
          <header className="page-header">
            <div>
              <span className="eyebrow">
                {new Date().toLocaleDateString("pt-BR", {
                  weekday: "long",
                  day: "numeric",
                  month: "long",
                })}
              </span>
              <h1>{current.title}</h1>
              <p>{current.lead}</p>
            </div>
            <div className="page-actions">
              {m.preview && (
                <span className="badge">Demonstração · dados fictícios</span>
              )}
              {ready && <NotificationBell m={m} center={notifications} />}
              {overview && (
                <button
                  className="ghost"
                  onClick={toggleAssistant}
                  aria-expanded={assistantOpen}
                  aria-label={
                    assistantOpen ? "Recolher assistente" : "Abrir assistente"
                  }
                >
                  {assistantOpen ? (
                    <PanelRightClose size={18} />
                  ) : (
                    <PanelRightOpen size={18} />
                  )}
                  Assistente
                </button>
              )}
              <button
                className="primary"
                onClick={() =>
                  m.setEditing({ ...newDemand(), front_id: m.front || 1 })
                }
                disabled={!ready}
              >
                <Plus size={18} />
                Nova demanda
              </button>
            </div>
          </header>
          {m.error && !m.editing && (
            <Callout
              icon={CircleAlert}
              tone="error"
              role="alert"
              action={
                <button
                  className="icon sm ghost"
                  onClick={() => m.setError("")}
                  aria-label="Fechar erro"
                >
                  <X size={16} />
                </button>
              }
            >
              {m.error}
            </Callout>
          )}
          {!ready ? (
            <section className="panel">
              <div className="empty">
                <Sparkles size={28} aria-hidden />
                <h2>
                  {m.busy ? "Iniciando sua central…" : "Bem-vindo ao Monitor"}
                </h2>
                <p>
                  O aplicativo desktop guarda suas demandas e e-mails neste
                  computador. Você também pode explorar uma demonstração com
                  dados fictícios, sem salvar nada.
                </p>
                <div className="button-row">
                  <button
                    className="primary"
                    onClick={() => void m.load()}
                    disabled={m.busy}
                  >
                    Tentar conectar
                  </button>
                  <button onClick={m.startDemo}>Explorar demonstração</button>
                </div>
              </div>
            </section>
          ) : (
            <>
              {withFronts.includes(m.page) && (
                <div className="toolbar">
                  <div
                    className="segmented"
                    role="group"
                    aria-label="Filtrar por frente"
                  >
                    {[0, 1, 2, 3, 4].map((n) => (
                      <button
                        key={n}
                        aria-pressed={m.front === n}
                        onClick={() => m.setFront(n)}
                      >
                        {n > 0 && (
                          <FrontIcon
                            src={m.prefs.front_icons[n - 1]}
                            name={frontLabel(n)}
                          />
                        )}
                        {n === 0 ? "Todas as frentes" : frontLabel(n)}
                      </button>
                    ))}
                  </div>
                  {withSearch.includes(m.page) && (
                    <label className="search">
                      <Search size={16} aria-hidden />
                      <input
                        aria-label="Buscar"
                        placeholder={
                          m.page === "Arquivos"
                            ? "Buscar arquivo…"
                            : "Buscar demanda…"
                        }
                        value={m.query}
                        onChange={(e) => m.setQuery(e.target.value)}
                      />
                    </label>
                  )}
                </div>
              )}
              {m.page === "Visão geral" && <Overview m={m} />}
              {m.page === "Demandas" && <Demands m={m} />}
              {m.page === "Lembretes" && <Reminders m={m} />}
              {m.page === "E-mails" && <Emails m={m} />}
              {m.page === "Sites" && <Sites m={m} />}
              {m.page === "Redes sociais" && <Social m={m} />}
              {m.page === "Arquivos" && <Files m={m} />}
              {m.page === "Assistente" && <AssistantPage a={assistant} />}
              {m.page === "Emerson" && <Emerson m={m} />}
              {m.page === "Configurações" && <SettingsPage m={m} />}
            </>
          )}
        </div>
      </main>
      {showAssistant && (
        <aside className="assistant" aria-label="Assistente">
          <AssistantHeader a={assistant} />
          <Chat chat={assistant.work} compact />
        </aside>
      )}
      {m.notice && (
        <div role="status" className="toast">
          <span className="dot" />
          {m.notice}
        </div>
      )}
      {m.editing && (
        <DemandModal
          value={m.editing}
          saving={m.saving}
          error={m.error}
          onClose={() => {
            m.setEditing(null);
            m.setError("");
          }}
          onSave={(value) => void m.saveDemand(value)}
        />
      )}
      {m.detail && (
        <DemandSheet
          demand={m.detail}
          history={history}
          persistent={m.connected}
          onClose={() => m.setDetail(null)}
          onEdit={() => {
            m.setEditing(m.detail);
            m.setDetail(null);
          }}
          onAdvance={() => {
            const order = Object.keys(stages);
            const next = order[order.indexOf(m.detail!.stage) + 1];
            if (next) m.moveDemand(m.detail!, next);
          }}
          onRemove={() => void m.removeDemand(m.detail!)}
          onRemind={() => {
            m.setReminderTarget(m.detail!.id);
            m.setDetail(null);
            m.setPage("Lembretes");
          }}
        />
      )}
    </div>
  );
}
