import { useCallback, useEffect, useRef, useState } from "react";
import { Bell, Check, X } from "lucide-react";
import { api, type MonitorNotification } from "../api";
import { demoNotifications } from "../demo";
import type { Monitor, Page } from "../store";
import { Empty } from "../ui";

export const notificationKindLabel: Record<string, string> = {
  emerson: "Emerson",
  decisao: "Decisão pendente",
  feedback: "Feedback",
  compromisso: "Compromisso próximo",
  email: "E-mail importante",
  site: "Site/serviço",
  formulario: "Formulário",
  sincronizacao: "Sincronização",
  atualizacao: "Atualização",
  lembrete: "Lembrete",
  resumo: "Resumo",
  instagram: "Instagram",
};

const timeOnly = (iso: string) =>
  new Date(iso).toLocaleTimeString("pt-BR", {
    hour: "2-digit",
    minute: "2-digit",
  });

/** Lista limpa agrupada por dia: Hoje, Ontem, depois a data. */
export function groupByDay(items: MonitorNotification[]) {
  const today = new Date();
  const yesterday = new Date(today.getTime() - 86400000);
  const label = (date: Date) =>
    date.toDateString() === today.toDateString()
      ? "Hoje"
      : date.toDateString() === yesterday.toDateString()
        ? "Ontem"
        : date.toLocaleDateString("pt-BR", {
            weekday: "long",
            day: "numeric",
            month: "long",
          });
  const groups: { label: string; items: MonitorNotification[] }[] = [];
  for (const item of items) {
    const name = label(new Date(item.created_at));
    const group = groups.find((g) => g.label === name);
    if (group) group.items.push(item);
    else groups.push({ label: name, items: [item] });
  }
  return groups;
}

export function useNotifications(m: Monitor) {
  const [items, setItems] = useState<MonitorNotification[]>(
    m.preview ? demoNotifications : [],
  );
  const refresh = useCallback(async () => {
    if (m.preview) {
      setItems(demoNotifications);
      return;
    }
    if (!m.connected) return;
    try {
      setItems(await api<MonitorNotification[]>("/notifications"));
    } catch {
      /* a central volta na próxima rodada; não interrompe o uso */
    }
  }, [m.connected, m.preview]);
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 30000);
    return () => clearInterval(timer);
  }, [refresh]);
  const unread = items.filter((n) => !n.read).length;
  const critical = items.filter(
    (n) => !n.read && n.severity === "critica",
  ).length;
  async function act(work: () => Promise<unknown>, local: () => void) {
    if (m.preview) {
      local();
      return;
    }
    try {
      await work();
      await refresh();
    } catch (e) {
      m.fail(e);
    }
  }
  return {
    items,
    unread,
    critical,
    refresh,
    markRead: (id: number) =>
      act(
        () => api(`/notifications/${id}/read`, "POST"),
        () =>
          setItems((old) =>
            old.map((n) => (n.id === id ? { ...n, read: true } : n)),
          ),
      ),
    markAllRead: () =>
      act(
        () => api("/notifications/read-all", "POST"),
        () => setItems((old) => old.map((n) => ({ ...n, read: true }))),
      ),
    dismiss: (id: number) =>
      act(
        () => api(`/notifications/${id}/dismiss`, "POST"),
        () => setItems((old) => old.filter((n) => n.id !== id)),
      ),
  };
}

export type NotificationsState = ReturnType<typeof useNotifications>;

export function NotificationBell({
  m,
  center,
}: {
  m: Monitor;
  center: NotificationsState;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent && event.key === "Escape")
        setOpen(false);
      if (
        event instanceof MouseEvent &&
        rootRef.current &&
        !rootRef.current.contains(event.target as Node)
      )
        setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  const openOrigin = (n: MonitorNotification) => {
    void center.markRead(n.id);
    setOpen(false);
    if (n.demand_id) {
      const demand = m.demands.find((d) => d.id === n.demand_id);
      if (demand) {
        m.setDetail(demand);
        return;
      }
    }
    if (n.action_page) m.setPage(n.action_page as Page);
  };
  return (
    <div className="notification-center" ref={rootRef}>
      <button
        className="ghost icon notification-bell"
        aria-label={
          center.unread
            ? `Notificações, ${center.unread} não lidas`
            : "Notificações"
        }
        aria-expanded={open}
        onClick={() => {
          setOpen((value) => !value);
          void center.refresh();
        }}
      >
        <Bell size={19} aria-hidden />
        {center.unread > 0 && (
          <span
            className={`notification-count${center.critical ? " critical" : ""}`}
          >
            {center.unread > 99 ? "99+" : center.unread}
          </span>
        )}
      </button>
      {open && (
        <section className="notification-panel" aria-label="Central de notificações">
          <header>
            <strong>Notificações</strong>
            {center.unread > 0 && (
              <button className="ghost sm" onClick={() => void center.markAllRead()}>
                <Check size={15} aria-hidden /> Marcar todas como lidas
              </button>
            )}
          </header>
          {center.items.length ? (
            <div className="notification-list simple">
              {groupByDay(center.items.slice(0, 30)).map((group) => (
                <section key={group.label} aria-label={group.label}>
                  <h4 className="notification-day">{group.label}</h4>
                  {group.items.map((n) => (
                    <article
                      key={n.id}
                      className={`notification-item simple${n.read ? " read" : ""}`}
                    >
                      <span
                        className={`notification-dot severity-${n.severity}`}
                        aria-hidden
                      />
                      <button
                        className="notification-open"
                        onClick={() => openOrigin(n)}
                      >
                        <strong className="truncate">{n.title}</strong>
                        <small className="truncate">
                          {notificationKindLabel[n.kind] ?? n.kind} ·{" "}
                          {timeOnly(n.created_at)}
                          {n.body ? ` · ${n.body}` : ""}
                        </small>
                      </button>
                      <span className="notification-actions">
                        {!n.read && (
                          <button
                            className="ghost sm"
                            aria-label={`Marcar como lida: ${n.title}`}
                            onClick={() => void center.markRead(n.id)}
                          >
                            <Check size={15} aria-hidden />
                          </button>
                        )}
                        <button
                          className="ghost sm"
                          aria-label={`Dispensar: ${n.title}`}
                          onClick={() => void center.dismiss(n.id)}
                        >
                          <X size={15} aria-hidden />
                        </button>
                      </span>
                    </article>
                  ))}
                </section>
              ))}
            </div>
          ) : (
            <Empty icon={Bell} text="Nada pede a sua atenção agora." />
          )}

        </section>
      )}
    </div>
  );
}
