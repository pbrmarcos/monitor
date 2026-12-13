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

const when = (iso: string) =>
  new Date(iso).toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });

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
            <div className="notification-list">
              {center.items.slice(0, 30).map((n) => (
                <article
                  key={n.id}
                  className={`notification-item${n.read ? " read" : ""} severity-${n.severity}`}
                >
                  <button
                    className="notification-open"
                    onClick={() => openOrigin(n)}
                  >
                    <span className="notification-meta">
                      {notificationKindLabel[n.kind] ?? n.kind} · {when(n.created_at)}
                      {!n.read && " · Nova"}
                    </span>
                    <strong>{n.title}</strong>
                    {n.body && <small>{n.body}</small>}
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
            </div>
          ) : (
            <Empty icon={Bell} text="Nada pede a sua atenção agora." />
          )}
          <footer>
            O Emerson separa o importante; falha de site/sync e decisão
            pendente aparecem aqui sem repetir.
          </footer>
        </section>
      )}
    </div>
  );
}
