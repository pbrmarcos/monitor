import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bell,
  CalendarDays,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  Mail,
  Plus,
  Settings2,
  Trash2,
  Workflow,
  X,
} from "lucide-react";
import {
  agendaEvents,
  agendaInvite,
  completeAgendaEvent,
  createAgendaEvent,
  deleteAgendaEvent,
  duplicateAgendaEvent,
  saveAgendaSettings,
  updateAgendaEvent,
  api,
  type AgendaEvent,
  type AgendaEventInput,
  type AgendaGoogleState,
  type AgendaInvite,
  type AgendaSettings,
} from "../api";
import { demoAgendaEvents, demoAgendaSettings } from "../demo";
import type { Monitor } from "../store";
import { Callout, frontLabel, Panel } from "../ui";
import type { Reminder } from "./Reminders";

/* ── Utilidades de data/hora ─────────────────────────────────────── */
export const snap15 = (minutes: number) => Math.round(minutes / 15) * 15;
export const HOUR_HEIGHT = 42;
const DAY_MS = 86400000;
export const startOfDay = (date: Date) => {
  const copy = new Date(date);
  copy.setHours(0, 0, 0, 0);
  return copy;
};
export const mondayOf = (date: Date) => {
  const day = startOfDay(date);
  day.setDate(day.getDate() - ((day.getDay() + 6) % 7));
  return day;
};
const addDays = (date: Date, days: number) => {
  const copy = new Date(date);
  copy.setDate(copy.getDate() + days);
  return copy;
};
const sameDay = (a: Date, b: Date) =>
  a.getFullYear() === b.getFullYear() &&
  a.getMonth() === b.getMonth() &&
  a.getDate() === b.getDate();
const timeOf = (date: Date) =>
  date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
const hourSetting = (value: number | string, fallback: number) => {
  const parsed =
    typeof value === "number" ? value : Number(String(value).split(":")[0]);
  return Number.isFinite(parsed) ? Math.min(24, Math.max(0, parsed)) : fallback;
};
const localInput = (date: Date) =>
  new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
const dateInput = (date: Date) => localInput(date).slice(0, 10);

/** Cores das frentes de trabalho: navy/ciano/azul WebQ, sem pastéis. */
const workColors: Record<number, string> = {
  1: "#0d213a",
  2: "#0094ec",
  3: "#00879e",
  4: "#33567f",
};
export function frontColor(
  frontId: number | null,
  settings: AgendaSettings,
): string {
  if (!frontId) return "#5c6b80";
  if (frontId >= 101)
    return (
      settings.personal_fronts.find((f) => f.id === frontId)?.color ??
      "#5c6b80"
    );
  return workColors[frontId] ?? "#33567f";
}
export function agendaFrontLabel(
  frontId: number | null,
  settings: AgendaSettings,
): string {
  if (!frontId) return "Sem frente";
  if (frontId >= 101)
    return (
      settings.personal_fronts.find((f) => f.id === frontId)?.name ??
      `Pessoal ${frontId - 100}`
    );
  return frontLabel(frontId);
}
export const allFronts = (settings: AgendaSettings) => [
  ...[1, 2, 3, 4].map((id) => ({
    id,
    name: frontLabel(id),
    color: frontColor(id, settings),
  })),
  ...settings.personal_fronts.map((f) => ({
    id: f.id,
    name: f.name,
    color: f.color,
  })),
];

export const isGoogleEvent = (event: AgendaEvent) => event.source === "google";
export function eventColor(event: AgendaEvent, settings: AgendaSettings): string {
  return isGoogleEvent(event) ? "#0094ec" : frontColor(event.front_id, settings);
}
export function eventFrontLabel(event: AgendaEvent, settings: AgendaSettings): string {
  return isGoogleEvent(event)
    ? "Google Agenda"
    : agendaFrontLabel(event.front_id, settings);
}
export function GoogleBadge() {
  return <span className="google-badge">Google Agenda</span>;
}
/** Compromissos de um dia (dia todo primeiro, depois por horário). */
export function eventsOnDay(events: AgendaEvent[], day: Date): AgendaEvent[] {
  return events
    .filter((event) => {
      const start = new Date(event.starts_at);
      const end = event.ends_at ? new Date(event.ends_at) : start;
      // Dia todo de vários dias e compromissos que atravessam a meia-noite
      // aparecem em todos os dias que ocupam.
      return start < addDays(startOfDay(day), 1) && end > startOfDay(day);
    })
    .sort(
      (a, b) =>
        Number(b.all_day) - Number(a.all_day) ||
        Date.parse(a.starts_at) - Date.parse(b.starts_at),
    );
}
/** Resumo compacto da semana: contagem e primeiros títulos por dia. */
export function weekSummary(events: AgendaEvent[], monday: Date) {
  return Array.from({ length: 7 }, (_, i) => {
    const day = addDays(monday, i);
    const rows = eventsOnDay(events, day).filter(
      (event) => event.status !== "cancelado",
    );
    return { day, count: rows.length, titles: rows.slice(0, 2).map((e) => e.title) };
  });
}

const defaultSettings: AgendaSettings = {
  view: "semana",
  show_weekend: true,
  day_start: 7,
  day_end: 20,
  default_duration: 60,
  default_front: 1,
  hidden_fronts: [],
  personal_fronts: demoAgendaSettings.personal_fronts,
};

/** Convite gerado no cliente (demonstração ou backend antigo). */
export function buildInvite(event: {
  title: string;
  starts_at: string;
  ends_at: string | null;
  location?: string | null;
  description?: string | null;
}): AgendaInvite {
  const start = new Date(event.starts_at);
  const end = event.ends_at
    ? new Date(event.ends_at)
    : new Date(start.getTime() + 3600000);
  const when = `${start.toLocaleDateString("pt-BR", { dateStyle: "full" })}, ${timeOf(start)}–${timeOf(end)}`;
  const subject = `Compromisso: ${event.title}`;
  const body = [
    `Olá! Segue o compromisso "${event.title}".`,
    "",
    `Quando: ${when}`,
    ...(event.location ? [`Onde: ${event.location}`] : []),
    ...(event.description ? ["", event.description] : []),
  ].join("\n");
  const stamp = (date: Date) =>
    date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const escape = (text: string) =>
    text.replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\n/g, "\\n");
  const ics = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Monitor//Agenda//PT-BR",
    "BEGIN:VEVENT",
    `UID:${Date.parse(event.starts_at)}@monitor.local`,
    `DTSTAMP:${stamp(new Date())}`,
    `DTSTART:${stamp(start)}`,
    `DTEND:${stamp(end)}`,
    `SUMMARY:${escape(event.title)}`,
    ...(event.location ? [`LOCATION:${escape(event.location)}`] : []),
    ...(event.description
      ? [`DESCRIPTION:${escape(event.description)}`]
      : []),
    "END:VEVENT",
    "END:VCALENDAR",
  ].join("\r\n");
  return {
    subject,
    body,
    ics,
    mailto: `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`,
  };
}

type ModalState = {
  event: AgendaEvent | null;
  start: Date;
  end: Date;
};
type DragPreview = { ref: string; start: Date; end: Date };

/** Distribui eventos sobrepostos em faixas lado a lado. */
function layoutDay(events: AgendaEvent[]) {
  const sorted = [...events].sort(
    (a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at),
  );
  const lanes: number[] = [];
  const placed = sorted.map((event) => {
    const start = Date.parse(event.starts_at);
    const end = event.ends_at ? Date.parse(event.ends_at) : start + 3600000;
    let lane = lanes.findIndex((laneEnd) => laneEnd <= start);
    if (lane === -1) {
      lane = lanes.length;
      lanes.push(end);
    } else lanes[lane] = end;
    return { event, lane };
  });
  return placed.map((item) => ({ ...item, lanes: Math.max(1, lanes.length) }));
}

export function Agenda({
  m,
  onNextEvent,
  variant = "full",
}: {
  m: Monitor;
  onNextEvent?: (event: AgendaEvent | null) => void;
  /** home: dia completo em destaque + semana resumida; full: grade editável. */
  variant?: "full" | "home";
}) {
  const home = variant === "home";
  const [anchor, setAnchor] = useState(() => startOfDay(new Date()));
  const [settings, setSettings] = useState<AgendaSettings>(
    m.preview ? demoAgendaSettings : defaultSettings,
  );
  const [events, setEvents] = useState<AgendaEvent[]>(() =>
    m.preview ? demoAgendaEvents() : [],
  );
  const [modal, setModal] = useState<ModalState | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [fallback, setFallback] = useState(false);
  const [google, setGoogle] = useState<AgendaGoogleState | null>(() =>
    m.preview
      ? {
          connected: true,
          email: "conta.exemplo@gmail.com",
          error: "",
          read_only: true,
          count: demoAgendaEvents().filter(isGoogleEvent).length,
        }
      : null,
  );
  const [working, setWorking] = useState(false);
  const [preview, setPreview] = useState<DragPreview | null>(null);
  const [now, setNow] = useState(() => new Date());
  const previewRef = useRef<DragPreview | null>(null);
  previewRef.current = preview;

  const view = (["semana", "dia", "lista"].includes(String(settings.view))
    ? settings.view
    : "semana") as "semana" | "dia" | "lista";
  const dayStart = hourSetting(settings.day_start, 7);
  const dayEnd = Math.max(dayStart + 1, hourSetting(settings.day_end, 20));
  const monday = mondayOf(anchor);
  const days = useMemo(() => {
    if (view === "dia") return [startOfDay(anchor)];
    if (view === "lista")
      return Array.from({ length: 14 }, (_, i) => addDays(startOfDay(anchor), i));
    const week = Array.from({ length: 7 }, (_, i) => addDays(monday, i));
    return settings.show_weekend ? week : week.slice(0, 5);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, anchor.getTime(), settings.show_weekend]);

  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(timer);
  }, []);

  async function load() {
    if (m.preview || !m.connected) return;
    try {
      const data = await agendaEvents(
        addDays(monday, -7).toISOString(),
        addDays(monday, 60).toISOString(),
      );
      setEvents(Array.isArray(data.events) ? data.events : []);
      setGoogle(data.google ?? null);
      if (data.settings)
        setSettings({ ...defaultSettings, ...data.settings });
      setFallback(false);
    } catch {
      // Backend anterior ao contrato: monta a agenda com lembretes e
      // demandas com data, sem bloquear a tela.
      try {
        const reminders = await api<Reminder[]>("/reminders").catch(
          () => [] as Reminder[],
        );
        const fromReminders: AgendaEvent[] = reminders
          .filter((r) => r.status !== "cancelado")
          .map((r) => ({
            ref: `reminder:${r.id}`,
            source: "reminder",
            id: r.id,
            title: r.text,
            starts_at: r.when,
            ends_at: new Date(Date.parse(r.when) + 3600000).toISOString(),
            all_day: false,
            front_id: null,
            location: "",
            description: "",
            status: r.status === "concluido" ? "concluido" : "pendente",
            demand_id: r.demand_id,
            reminder_minutes: null,
          }));
        const fromDemands: AgendaEvent[] = m.visible
          .filter((d) => d.due || d.return_date)
          .map((d) => {
            const date = (d.due || d.return_date) as string;
            const start = new Date(`${date}T09:00:00`);
            return {
              ref: `demand:${d.id}`,
              source: "demand",
              id: d.id,
              title: d.title,
              starts_at: start.toISOString(),
              ends_at: new Date(start.getTime() + 3600000).toISOString(),
              all_day: false,
              front_id: d.front_id,
              location: "",
              description: d.next_action,
              status: "pendente",
              demand_id: d.id,
              reminder_minutes: null,
            };
          });
        setEvents([...fromReminders, ...fromDemands]);
        setFallback(true);
      } catch {
        setEvents([]);
        setFallback(true);
      }
    }
  }
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.connected, m.preview, anchor.getTime(), view]);

  const visibleEvents = events.filter(
    (event) =>
      !event.front_id || !settings.hidden_fronts.includes(event.front_id),
  );
  useEffect(() => {
    if (!onNextEvent) return;
    const upcoming = [...visibleEvents]
      .filter(
        (event) =>
          event.status !== "concluido" &&
          event.status !== "cancelado" &&
          Date.parse(event.ends_at ?? event.starts_at) > Date.now(),
      )
      .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at));
    // Compromisso com hora vem antes do evento de dia todo já começado.
    const next =
      upcoming.find(
        (event) => !event.all_day && Date.parse(event.starts_at) > Date.now(),
      ) ??
      upcoming.find((event) => !event.all_day) ??
      upcoming[0] ??
      null;
    onNextEvent(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, settings.hidden_fronts]);

  function applySettings(next: AgendaSettings) {
    setSettings(next);
    if (m.connected && !m.preview)
      void saveAgendaSettings(next).catch((e) => m.fail(e));
  }

  async function mutate(work: () => Promise<void>, notice: string) {
    setWorking(true);
    try {
      await work();
      m.setNotice(notice);
      return true;
    } catch (e) {
      m.fail(e);
      void load();
      return false;
    } finally {
      setWorking(false);
    }
  }

  /** Cria/edita: na demonstração e no fallback, resolve localmente. */
  async function saveEvent(
    input: AgendaEventInput,
    existing: AgendaEvent | null,
  ) {
    if (m.preview) {
      const saved: AgendaEvent = existing
        ? { ...existing, ...input }
        : {
            ...input,
            ref: `event:${Date.now()}`,
            source: "event",
            id: Date.now(),
            status: "pendente",
            demand_id: null,
          };
      setEvents((old) =>
        existing
          ? old.map((e) => (e.ref === existing.ref ? saved : e))
          : [...old, saved],
      );
      m.setNotice(existing ? "Compromisso atualizado." : "Compromisso criado.");
      return true;
    }
    if (fallback) {
      return mutate(async () => {
        if (existing?.source === "reminder")
          await api(`/reminders/${existing.id}`, "PUT", {
            text: input.title,
            when: input.starts_at,
            demand_id: existing.demand_id ?? null,
          });
        else if (!existing)
          await api("/reminders", "POST", {
            text: input.title,
            when: input.starts_at,
            demand_id: null,
          });
        await load();
      }, existing ? "Compromisso atualizado." : "Compromisso criado.");
    }
    return mutate(async () => {
      if (existing) await updateAgendaEvent(existing.ref, input);
      else await createAgendaEvent(input);
      await load();
    }, existing ? "Compromisso atualizado." : "Compromisso criado.");
  }

  async function moveEvent(event: AgendaEvent, start: Date, end: Date) {
    const input: Partial<AgendaEventInput> = {
      starts_at: start.toISOString(),
      ends_at: end.toISOString(),
    };
    setEvents((old) =>
      old.map((e) => (e.ref === event.ref ? { ...e, ...input } : e)),
    );
    if (m.preview) {
      m.setNotice("Compromisso movido.");
      return;
    }
    await mutate(async () => {
      if (fallback && event.source === "reminder")
        await api(`/reminders/${event.id}`, "PUT", {
          text: event.title,
          when: input.starts_at,
          demand_id: event.demand_id ?? null,
        });
      else if (!fallback) await updateAgendaEvent(event.ref, input);
      await load();
    }, "Compromisso movido.");
  }

  function openCreate(start: Date) {
    const end = new Date(
      start.getTime() + (settings.default_duration || 60) * 60000,
    );
    setModal({ event: null, start, end });
  }
  function openEdit(event: AgendaEvent) {
    if (event.source === "demand" && event.demand_id) {
      const demand = m.demands.find((d) => d.id === event.demand_id);
      if (demand) {
        m.setDetail(demand);
        return;
      }
    }
    setModal({
      event,
      start: new Date(event.starts_at),
      end: event.ends_at
        ? new Date(event.ends_at)
        : new Date(Date.parse(event.starts_at) + 3600000),
    });
  }

  /* Arrastar para mover e borda inferior para redimensionar (snap 15min). */
  function startDrag(
    pointer: React.PointerEvent,
    event: AgendaEvent,
    mode: "move" | "resize",
  ) {
    if (event.all_day || event.source === "demand" || isGoogleEvent(event)) return;
    pointer.stopPropagation();
    const column = (pointer.currentTarget as HTMLElement).closest(
      "[data-day-col]",
    ) as HTMLElement | null;
    const columnWidth = column?.getBoundingClientRect().width || 1;
    const originX = pointer.clientX;
    const originY = pointer.clientY;
    const origStart = new Date(event.starts_at);
    const origEnd = event.ends_at
      ? new Date(event.ends_at)
      : new Date(origStart.getTime() + 3600000);
    let moved = false;
    const onMove = (move: PointerEvent) => {
      const dx = move.clientX - originX;
      const dy = move.clientY - originY;
      if (!moved && Math.hypot(dx, dy) < 5) return;
      moved = true;
      const minuteDelta = snap15((dy / HOUR_HEIGHT) * 60);
      if (mode === "resize") {
        const end = new Date(
          Math.max(
            origStart.getTime() + 15 * 60000,
            origEnd.getTime() + minuteDelta * 60000,
          ),
        );
        setPreview({ ref: event.ref, start: origStart, end });
      } else {
        const dayDelta = Math.round(dx / columnWidth);
        const start = new Date(
          origStart.getTime() + dayDelta * DAY_MS + minuteDelta * 60000,
        );
        const end = new Date(
          start.getTime() + (origEnd.getTime() - origStart.getTime()),
        );
        setPreview({ ref: event.ref, start, end });
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      const result = previewRef.current;
      setPreview(null);
      if (!moved) {
        if (mode === "move") openEdit(event);
        return;
      }
      if (
        result &&
        (result.start.getTime() !== origStart.getTime() ||
          result.end.getTime() !== origEnd.getTime())
      )
        void moveEvent(event, result.start, result.end);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  const rangeLabel =
    view === "dia"
      ? anchor.toLocaleDateString("pt-BR", {
          weekday: "long",
          day: "numeric",
          month: "long",
        })
      : view === "lista"
        ? `Próximos 14 dias a partir de ${anchor.toLocaleDateString("pt-BR", { day: "numeric", month: "short" })}`
        : `${monday.toLocaleDateString("pt-BR", { day: "numeric", month: "short" })} – ${addDays(monday, 6).toLocaleDateString("pt-BR", { day: "numeric", month: "short" })}`;
  const step = home ? 7 : view === "dia" ? 1 : 7;

  return (
    <Panel
      title="Sua agenda"
      className="agenda-panel"
      action={
        <div className="agenda-toolbar">
          <button
            className="ghost sm"
            onClick={() => setAnchor(addDays(anchor, -step))}
            aria-label="Período anterior"
          >
            <ChevronLeft size={16} aria-hidden />
          </button>
          <button
            className="ghost sm"
            onClick={() => setAnchor(startOfDay(new Date()))}
          >
            Hoje
          </button>
          <button
            className="ghost sm"
            onClick={() => setAnchor(addDays(anchor, step))}
            aria-label="Próximo período"
          >
            <ChevronRight size={16} aria-hidden />
          </button>
          {!home && (
          <div className="segmented" role="group" aria-label="Visão da agenda">
            {(
              [
                ["semana", "Semana"],
                ["dia", "Dia"],
                ["lista", "Lista"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                className="sm"
                aria-pressed={view === id}
                onClick={() => applySettings({ ...settings, view: id })}
              >
                {label}
              </button>
            ))}
          </div>
          )}
          <button
            className="ghost sm"
            aria-expanded={settingsOpen}
            onClick={() => setSettingsOpen(!settingsOpen)}
          >
            <Settings2 size={16} aria-hidden /> Ajustes
          </button>
          <button
            className="primary sm"
            onClick={() => {
              const start = new Date();
              start.setMinutes(start.getMinutes() < 30 ? 30 : 0, 0, 0);
              if (start.getTime() <= Date.now())
                start.setTime(start.getTime() + 3600000);
              openCreate(start);
            }}
          >
            <Plus size={16} aria-hidden /> Novo compromisso
          </button>
        </div>
      }
    >
      <div className="agenda-meta">
        <strong>{rangeLabel}</strong>
        <span>
          {home
            ? "Clique num dia da semana para ver o dia completo · clique no compromisso para abrir"
            : "Clique num horário vazio para criar · arraste para mover · clique no compromisso para editar"}
        </span>
      </div>
      {google?.error ? (
        <div className="agenda-note">
          <Callout tone="error" role="alert">
            {google.error} Os compromissos deste computador continuam aqui.
          </Callout>
        </div>
      ) : google?.connected ? (
        <p className="agenda-google-note">
          <GoogleBadge /> conectado{google.email ? ` (${google.email})` : ""}:
          os compromissos dessa conta aparecem aqui e são somente leitura no
          Monitor; as demandas com data vão para ela.
        </p>
      ) : (
        !m.preview &&
        !fallback && (
          <p className="agenda-google-note">
            Quer ver aqui os compromissos da sua conta Google conectada
            (ex.: pbrmarcos@gmail.com)?{" "}
            <button
              className="link"
              onClick={() => m.setPage("Configurações")}
            >
              Conectar em Configurações › Google Agenda
            </button>
          </p>
        )
      )}
      {fallback && !m.preview && (
        <div className="agenda-note">
          <Callout>
            Agenda montada com lembretes e demandas deste computador. Quando o
            backend novo estiver ativo, os compromissos completos aparecem
            aqui.
          </Callout>
        </div>
      )}
      <div className="agenda-legend" aria-label="Filtrar por frente">
        {allFronts(settings).map((front) => {
          const hidden = settings.hidden_fronts.includes(front.id);
          return (
            <button
              key={front.id}
              className={`agenda-chip${hidden ? " off" : ""}`}
              aria-pressed={!hidden}
              aria-label={`${hidden ? "Mostrar" : "Ocultar"} ${front.name} na agenda`}
              onClick={() =>
                applySettings({
                  ...settings,
                  hidden_fronts: hidden
                    ? settings.hidden_fronts.filter((id) => id !== front.id)
                    : [...settings.hidden_fronts, front.id],
                })
              }
            >
              <span
                className="agenda-dot"
                style={{ background: front.color }}
                aria-hidden
              />
              {front.name}
            </button>
          );
        })}
      </div>
      {settingsOpen && (
        <AgendaSettingsForm
          settings={settings}
          onChange={applySettings}
          dayStart={dayStart}
          dayEnd={dayEnd}
        />
      )}
      {home ? (
        <HomeAgenda
          monday={monday}
          focus={startOfDay(anchor)}
          events={visibleEvents}
          settings={settings}
          now={now}
          onFocus={(day) => setAnchor(day)}
          onOpen={openEdit}
          onCreate={openCreate}
        />
      ) : view === "lista" ? (
        <AgendaList
          days={days}
          events={visibleEvents}
          settings={settings}
          onOpen={openEdit}
          onCreate={openCreate}
        />
      ) : (
        <div
          className="agenda-grid-wrap"
          style={
            {
              "--agenda-days": days.length,
              "--agenda-height": `${(dayEnd - dayStart) * HOUR_HEIGHT}px`,
            } as React.CSSProperties
          }
        >
          <div className="agenda-hours" aria-hidden>
            <span className="agenda-corner" />
            {Array.from({ length: dayEnd - dayStart }, (_, i) => (
              <span
                key={i}
                className="agenda-hour"
                style={{ height: HOUR_HEIGHT }}
              >
                {String(dayStart + i).padStart(2, "0")}:00
              </span>
            ))}
          </div>
          <div className="agenda-days">
            {days.map((day) => {
              const dayEvents = visibleEvents.filter((event) =>
                sameDay(new Date(event.starts_at), day),
              );
              const allDay = dayEvents.filter((e) => e.all_day);
              const timed = layoutDay(dayEvents.filter((e) => !e.all_day));
              const isToday = sameDay(day, now);
              const nowTop =
                ((now.getHours() * 60 + now.getMinutes() - dayStart * 60) /
                  60) *
                HOUR_HEIGHT;
              return (
                <div
                  className={`agenda-day${isToday ? " today" : ""}`}
                  key={day.toISOString()}
                >
                  <header className="agenda-day-head">
                    <span>
                      {day.toLocaleDateString("pt-BR", { weekday: "short" })}
                    </span>
                    <strong>{day.getDate()}</strong>
                    {isToday && <span className="badge ai">Hoje</span>}
                  </header>
                  <div className="agenda-allday">
                    {allDay.map((event) => (
                      <button
                        key={event.ref}
                        className="agenda-allday-item"
                        style={
                          {
                            "--front": eventColor(event, settings),
                          } as React.CSSProperties
                        }
                        onClick={() => openEdit(event)}
                        title={event.title}
                      >
                        {event.title}
                      </button>
                    ))}
                  </div>
                  <div
                    className="agenda-col"
                    data-day-col
                    role="button"
                    tabIndex={0}
                    aria-label={`Criar compromisso em ${day.toLocaleDateString("pt-BR")}`}
                    style={{
                      height: (dayEnd - dayStart) * HOUR_HEIGHT,
                      backgroundSize: `100% ${HOUR_HEIGHT}px`,
                    }}
                    onClick={(click) => {
                      const rect = (
                        click.currentTarget as HTMLElement
                      ).getBoundingClientRect();
                      const minutes =
                        dayStart * 60 +
                        snap15(((click.clientY - rect.top) / HOUR_HEIGHT) * 60);
                      const start = new Date(day);
                      start.setMinutes(minutes, 0, 0);
                      openCreate(start);
                    }}
                    onKeyDown={(key) => {
                      if (key.key === "Enter") {
                        const start = new Date(day);
                        start.setHours(9, 0, 0, 0);
                        openCreate(start);
                      }
                    }}
                  >
                    {isToday &&
                      nowTop >= 0 &&
                      nowTop <= (dayEnd - dayStart) * HOUR_HEIGHT && (
                        <div
                          className="agenda-now"
                          style={{ top: nowTop }}
                          aria-hidden
                        >
                          <span>{timeOf(now)}</span>
                        </div>
                      )}
                    {timed.map(({ event, lane, lanes }) => {
                      const dragging = preview?.ref === event.ref;
                      const start = dragging
                        ? preview.start
                        : new Date(event.starts_at);
                      const end = dragging
                        ? preview.end
                        : event.ends_at
                          ? new Date(event.ends_at)
                          : new Date(start.getTime() + 3600000);
                      if (dragging && !sameDay(start, day)) return null;
                      const top =
                        ((start.getHours() * 60 +
                          start.getMinutes() -
                          dayStart * 60) /
                          60) *
                        HOUR_HEIGHT;
                      const height = Math.max(
                        22,
                        ((end.getTime() - start.getTime()) / 3600000) *
                          HOUR_HEIGHT,
                      );
                      const done = event.status === "concluido";
                      return (
                        <div
                          key={event.ref}
                          className={`agenda-event${done ? " done" : ""}${dragging ? " dragging" : ""}`}
                          role="button"
                          tabIndex={0}
                          aria-label={`${event.title}, ${timeOf(start)} às ${timeOf(end)}`}
                          title={`${event.title} · ${eventFrontLabel(event, settings)}`}
                          style={
                            {
                              top,
                              height,
                              left: `calc(${(lane / lanes) * 100}% + 2px)`,
                              width: `calc(${100 / lanes}% - 4px)`,
                              "--front": eventColor(event, settings),
                            } as React.CSSProperties
                          }
                          onPointerDown={(pointer) =>
                            startDrag(pointer, event, "move")
                          }
                          onClick={(click) => click.stopPropagation()}
                          onKeyDown={(key) => {
                            if (key.key === "Enter" || key.key === " ") {
                              key.preventDefault();
                              openEdit(event);
                            }
                            if (
                              key.altKey &&
                              key.key.startsWith("Arrow") &&
                              !isGoogleEvent(event)
                            ) {
                              key.preventDefault();
                              const delta =
                                key.key === "ArrowDown"
                                  ? 15
                                  : key.key === "ArrowUp"
                                    ? -15
                                    : key.key === "ArrowRight"
                                      ? 1440
                                      : -1440;
                              void moveEvent(
                                event,
                                new Date(start.getTime() + delta * 60000),
                                new Date(end.getTime() + delta * 60000),
                              );
                            }
                          }}
                        >
                          <small>
                            {timeOf(start)}–{timeOf(end)}
                            {event.source === "demand" && (
                              <Workflow size={11} aria-hidden />
                            )}
                            {event.source === "reminder" && (
                              <Bell size={11} aria-hidden />
                            )}
                            {isGoogleEvent(event) && <GoogleBadge />}
                          </small>
                          <strong>{event.title}</strong>
                          {height > 68 && event.location && (
                            <span>{event.location}</span>
                          )}
                          <span
                            className="agenda-resize"
                            aria-hidden
                            onPointerDown={(pointer) =>
                              startDrag(pointer, event, "resize")
                            }
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
      {modal && (
        <EventModal
          key={modal.event?.ref ?? `new-${modal.start.getTime()}`}
          m={m}
          settings={settings}
          modal={modal}
          working={working}
          fallback={fallback}
          onClose={() => setModal(null)}
          onSave={async (input) => {
            if (await saveEvent(input, modal.event)) setModal(null);
          }}
          onDelete={async () => {
            const event = modal.event;
            if (!event) return;
            if (m.preview) {
              setEvents((old) => old.filter((e) => e.ref !== event.ref));
              m.setNotice("Compromisso excluído.");
              setModal(null);
              return;
            }
            if (
              await mutate(async () => {
                if (fallback && event.source === "reminder")
                  await api(`/reminders/${event.id}/cancel`, "POST");
                else if (!fallback) await deleteAgendaEvent(event.ref);
                await load();
              }, "Compromisso excluído.")
            )
              setModal(null);
          }}
          onComplete={async () => {
            const event = modal.event;
            if (!event) return;
            if (m.preview) {
              setEvents((old) =>
                old.map((e) =>
                  e.ref === event.ref ? { ...e, status: "concluido" } : e,
                ),
              );
              m.setNotice("Compromisso concluído.");
              setModal(null);
              return;
            }
            if (
              await mutate(async () => {
                if (fallback && event.source === "reminder")
                  await api(`/reminders/${event.id}/complete`, "POST");
                else if (!fallback) await completeAgendaEvent(event.ref);
                await load();
              }, "Compromisso concluído.")
            )
              setModal(null);
          }}
          onDuplicate={async () => {
            const event = modal.event;
            if (!event) return;
            if (m.preview || fallback) {
              const copy: AgendaEvent = {
                ...event,
                ref: `event:${Date.now()}`,
                id: Date.now(),
                source: "event",
                status: "pendente",
              };
              if (m.preview) setEvents((old) => [...old, copy]);
              else
                await saveEvent(
                  {
                    title: event.title,
                    starts_at: event.starts_at,
                    ends_at: event.ends_at,
                    all_day: event.all_day,
                    front_id: event.front_id,
                    location: event.location ?? "",
                    description: event.description ?? "",
                    reminder_minutes: event.reminder_minutes ?? null,
                  },
                  null,
                );
              m.setNotice("Compromisso duplicado.");
              setModal(null);
              return;
            }
            if (
              await mutate(async () => {
                await duplicateAgendaEvent(event.ref);
                await load();
              }, "Compromisso duplicado.")
            )
              setModal(null);
          }}
          onInvite={async (input) => {
            const event = modal.event;
            if (!event || m.preview || fallback) return buildInvite(input);
            try {
              return await agendaInvite(event.ref);
            } catch {
              return buildInvite(input);
            }
          }}
        />
      )}
    </Panel>
  );
}

/**
 * Home: semana resumida em faixa compacta (chips/contagem por dia) e o dia
 * em destaque completo, em linha do tempo. Clicar num dia o torna o destaque.
 */
function HomeAgenda({
  monday,
  focus,
  events,
  settings,
  now,
  onFocus,
  onOpen,
  onCreate,
}: {
  monday: Date;
  focus: Date;
  events: AgendaEvent[];
  settings: AgendaSettings;
  now: Date;
  onFocus: (day: Date) => void;
  onOpen: (event: AgendaEvent) => void;
  onCreate: (start: Date) => void;
}) {
  const summary = weekSummary(events, monday);
  const rows = eventsOnDay(events, focus).filter(
    (event) => event.status !== "cancelado",
  );
  const isToday = sameDay(focus, now);
  const focusLabel = focus.toLocaleDateString("pt-BR", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
  let nowShown = false;
  return (
    <div className="home-agenda-body">
      <div className="week-strip" role="group" aria-label="Semana resumida">
        {summary.map(({ day, count, titles }) => {
          const selected = sameDay(day, focus);
          const today = sameDay(day, now);
          return (
            <button
              key={day.toISOString()}
              className={`week-day${selected ? " selected" : ""}${today ? " today" : ""}`}
              aria-pressed={selected}
              aria-label={`${day.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" })}: ${count} ${count === 1 ? "compromisso" : "compromissos"}`}
              onClick={() => onFocus(startOfDay(day))}
            >
              <span className="week-day-head">
                <span>
                  {day.toLocaleDateString("pt-BR", { weekday: "short" })}
                </span>
                <strong>{day.getDate()}</strong>
                {count > 0 && <span className="badge">{count}</span>}
              </span>
              {titles.map((title) => (
                <span className="week-chip" key={title}>
                  {title}
                </span>
              ))}
              {count > titles.length && (
                <span className="week-more">+{count - titles.length} mais</span>
              )}
              {count === 0 && <span className="week-empty">livre</span>}
            </button>
          );
        })}
      </div>
      <section
        className="day-timeline"
        aria-label={`Dia completo: ${focusLabel}`}
      >
        <header className="day-timeline-head">
          <strong>
            {isToday ? "Hoje" : focusLabel}
            <span className="badge">
              {rows.length}{" "}
              {rows.length === 1 ? "compromisso" : "compromissos"}
            </span>
          </strong>
          <button
            className="ghost sm"
            onClick={() => {
              const start = new Date(focus);
              if (isToday) {
                const next = new Date(now.getTime() + 3600000);
                next.setMinutes(next.getMinutes() < 30 ? 30 : 0, 0, 0);
                onCreate(next);
              } else {
                start.setHours(9, 0, 0, 0);
                onCreate(start);
              }
            }}
          >
            <Plus size={14} aria-hidden /> Novo neste dia
          </button>
        </header>
        {rows.length ? (
          rows.map((event) => {
            const start = new Date(event.starts_at);
            const end = event.ends_at
              ? new Date(event.ends_at)
              : new Date(start.getTime() + 3600000);
            const past = isToday && end.getTime() <= now.getTime();
            const showNow =
              isToday &&
              !nowShown &&
              !event.all_day &&
              start.getTime() > now.getTime();
            if (showNow) nowShown = true;
            return (
              <div key={event.ref}>
                {showNow && (
                  <div className="day-now" aria-label={`Agora, ${timeOf(now)}`}>
                    <span>agora · {timeOf(now)}</span>
                  </div>
                )}
                <button
                  className={`day-row${past ? " past" : ""}`}
                  onClick={() => onOpen(event)}
                >
                  <span className="day-when">
                    {event.all_day
                      ? "Dia todo"
                      : `${timeOf(start)}–${timeOf(end)}`}
                  </span>
                  <span
                    className="agenda-dot"
                    style={{ background: eventColor(event, settings) }}
                    aria-hidden
                  />
                  <span className="row-body">
                    <strong
                      className={
                        event.status === "concluido" ? "done-text" : ""
                      }
                    >
                      {event.title}
                    </strong>
                    <small>
                      {eventFrontLabel(event, settings)}
                      {event.location ? ` · ${event.location}` : ""}
                    </small>
                  </span>
                  {isGoogleEvent(event) && <GoogleBadge />}
                </button>
              </div>
            );
          })
        ) : (
          <p className="agenda-list-empty">
            Nada agendado neste dia. Clique em “Novo neste dia” para criar o
            primeiro compromisso.
          </p>
        )}
      </section>
    </div>
  );
}

function AgendaList({
  days,
  events,
  settings,
  onOpen,
  onCreate,
}: {
  days: Date[];
  events: AgendaEvent[];
  settings: AgendaSettings;
  onOpen: (event: AgendaEvent) => void;
  onCreate: (start: Date) => void;
}) {
  const today = startOfDay(new Date());
  return (
    <div className="agenda-list">
      {days.map((day) => {
        const rows = events
          .filter((event) => sameDay(new Date(event.starts_at), day))
          .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at));
        return (
          <section key={day.toISOString()} aria-label={day.toLocaleDateString("pt-BR")}>
            <header>
              <strong>
                {sameDay(day, today)
                  ? "Hoje"
                  : day.toLocaleDateString("pt-BR", {
                      weekday: "long",
                      day: "numeric",
                      month: "short",
                    })}
              </strong>
              <button
                className="ghost sm"
                onClick={() => {
                  const start = new Date(day);
                  start.setHours(9, 0, 0, 0);
                  onCreate(start);
                }}
              >
                <Plus size={14} aria-hidden /> Novo
              </button>
            </header>
            {rows.length ? (
              rows.map((event) => (
                <button
                  key={event.ref}
                  className="agenda-list-row"
                  onClick={() => onOpen(event)}
                >
                  <span
                    className="agenda-dot"
                    style={{ background: eventColor(event, settings) }}
                    aria-hidden
                  />
                  <span className="agenda-list-when">
                    {event.all_day
                      ? "Dia todo"
                      : `${timeOf(new Date(event.starts_at))}${event.ends_at ? `–${timeOf(new Date(event.ends_at))}` : ""}`}
                  </span>
                  <span className="row-body">
                    <strong className={event.status === "concluido" ? "done-text" : ""}>
                      {event.title}
                    </strong>
                    <small>
                      {eventFrontLabel(event, settings)}
                      {event.location ? ` · ${event.location}` : ""}
                      {isGoogleEvent(event) && (
                        <>
                          {" "}
                          <GoogleBadge />
                        </>
                      )}
                    </small>
                  </span>
                </button>
              ))
            ) : (
              <p className="agenda-list-empty">Nada agendado.</p>
            )}
          </section>
        );
      })}
    </div>
  );
}

function AgendaSettingsForm({
  settings,
  onChange,
  dayStart,
  dayEnd,
}: {
  settings: AgendaSettings;
  onChange: (next: AgendaSettings) => void;
  dayStart: number;
  dayEnd: number;
}) {
  const [personal, setPersonal] = useState(settings.personal_fronts);
  useEffect(() => setPersonal(settings.personal_fronts), [settings.personal_fronts]);
  const hours = Array.from({ length: 25 }, (_, i) => i);
  return (
    <div className="agenda-settings" aria-label="Configurações da agenda">
      <label className="check">
        <input
          type="checkbox"
          checked={settings.show_weekend}
          onChange={(e) =>
            onChange({ ...settings, show_weekend: e.target.checked })
          }
        />
        Mostrar fim de semana
      </label>
      <label className="field">
        Grade começa às
        <select
          aria-label="Hora inicial da grade"
          value={dayStart}
          onChange={(e) =>
            onChange({ ...settings, day_start: Number(e.target.value) })
          }
        >
          {hours.slice(0, 24).map((h) => (
            <option key={h} value={h}>
              {String(h).padStart(2, "0")}:00
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        Grade termina às
        <select
          aria-label="Hora final da grade"
          value={dayEnd}
          onChange={(e) =>
            onChange({ ...settings, day_end: Number(e.target.value) })
          }
        >
          {hours.slice(1).map((h) => (
            <option key={h} value={h}>
              {String(h).padStart(2, "0")}:00
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        Duração padrão
        <select
          aria-label="Duração padrão"
          value={settings.default_duration}
          onChange={(e) =>
            onChange({ ...settings, default_duration: Number(e.target.value) })
          }
        >
          {[15, 30, 45, 60, 90, 120].map((minutes) => (
            <option key={minutes} value={minutes}>
              {minutes} min
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        Frente padrão
        <select
          aria-label="Frente padrão"
          value={settings.default_front ?? ""}
          onChange={(e) =>
            onChange({
              ...settings,
              default_front: e.target.value ? Number(e.target.value) : null,
            })
          }
        >
          <option value="">Sem frente</option>
          {allFronts(settings).map((front) => (
            <option key={front.id} value={front.id}>
              {front.name}
            </option>
          ))}
        </select>
      </label>
      <fieldset className="agenda-personal">
        <legend>Frentes pessoais</legend>
        {personal.map((front, index) => (
          <div className="agenda-personal-row" key={front.id}>
            <input
              type="color"
              aria-label={`Cor de ${front.name}`}
              value={front.color}
              onChange={(e) =>
                setPersonal(
                  personal.map((f, i) =>
                    i === index ? { ...f, color: e.target.value } : f,
                  ),
                )
              }
            />
            <input
              aria-label={`Nome da frente pessoal ${index + 1}`}
              value={front.name}
              maxLength={40}
              onChange={(e) =>
                setPersonal(
                  personal.map((f, i) =>
                    i === index ? { ...f, name: e.target.value } : f,
                  ),
                )
              }
            />
          </div>
        ))}
        <button
          className="sm"
          onClick={() => onChange({ ...settings, personal_fronts: personal })}
        >
          Salvar frentes pessoais
        </button>
      </fieldset>
    </div>
  );
}

function EventModal({
  m,
  settings,
  modal,
  working,
  onClose,
  onSave,
  onDelete,
  onComplete,
  onDuplicate,
  onInvite,
}: {
  m: Monitor;
  settings: AgendaSettings;
  modal: ModalState;
  working: boolean;
  fallback: boolean;
  onClose: () => void;
  onSave: (input: AgendaEventInput) => Promise<void>;
  onDelete: () => Promise<void>;
  onComplete: () => Promise<void>;
  onDuplicate: () => Promise<void>;
  onInvite: (input: AgendaEventInput) => Promise<AgendaInvite>;
}) {
  const event = modal.event;
  const [title, setTitle] = useState(event?.title ?? "");
  const [date, setDate] = useState(dateInput(modal.start));
  const [startTime, setStartTime] = useState(
    localInput(modal.start).slice(11, 16),
  );
  const [endTime, setEndTime] = useState(localInput(modal.end).slice(11, 16));
  const [allDay, setAllDay] = useState(event?.all_day ?? false);
  const [frontId, setFrontId] = useState<string>(
    String(event?.front_id ?? settings.default_front ?? ""),
  );
  const [location, setLocation] = useState(event?.location ?? "");
  const [description, setDescription] = useState(event?.description ?? "");
  const [reminder, setReminder] = useState<string>(
    event?.reminder_minutes === null || event?.reminder_minutes === undefined
      ? event
        ? ""
        : "15"
      : String(event.reminder_minutes),
  );
  const [invite, setInvite] = useState<AgendaInvite | null>(null);
  const [copied, setCopied] = useState("");
  const dialogRef = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = dialogRef.current;
    try {
      if (dialog && !dialog.open) dialog.showModal();
    } catch {
      /* ambiente sem showModal: abre sem modal, mas visível */
      dialog?.setAttribute("open", "");
    }
    if (dialog && !dialog.open) dialog.setAttribute("open", "");
    return () => {
      try {
        dialog?.close();
      } catch {
        /* já fechado */
      }
    };
  }, []);

  const input = (): AgendaEventInput => {
    const start = allDay
      ? new Date(`${date}T00:00:00`)
      : new Date(`${date}T${startTime}:00`);
    let end = allDay
      ? new Date(start.getTime() + DAY_MS)
      : new Date(`${date}T${endTime}:00`);
    if (end.getTime() <= start.getTime())
      end = new Date(start.getTime() + 30 * 60000);
    return {
      title: title.trim(),
      starts_at: start.toISOString(),
      ends_at: end.toISOString(),
      all_day: allDay,
      front_id: frontId ? Number(frontId) : null,
      location: location.trim(),
      description: description.trim(),
      reminder_minutes: reminder === "" ? null : Number(reminder),
    };
  };
  async function copy(text: string, label: string) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setCopied(label);
    m.setNotice(`${label} copiado.`);
  }
  function downloadIcs() {
    if (!invite) return;
    const url = URL.createObjectURL(
      new Blob([invite.ics], { type: "text/calendar" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `${title.trim() || "compromisso"}.ics`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (event && isGoogleEvent(event)) {
    const start = new Date(event.starts_at);
    const end = event.ends_at
      ? new Date(event.ends_at)
      : new Date(start.getTime() + 3600000);
    return (
      <dialog ref={dialogRef} className="modal agenda-modal" onCancel={onClose}>
        <header>
          <div>
            <span className="eyebrow">Compromisso do Google Agenda</span>
            <h2>{event.title}</h2>
          </div>
          <button
            type="button"
            className="icon ghost"
            onClick={onClose}
            aria-label="Fechar"
          >
            <X size={20} />
          </button>
        </header>
        <div className="panel-body">
          <p>
            <GoogleBadge /> Somente leitura no Monitor: para alterar ou
            excluir, abra no Google Agenda.
          </p>
          <dl className="facts">
            <div>
              <dt>Quando</dt>
              <dd>
                {start.toLocaleDateString("pt-BR", {
                  weekday: "long",
                  day: "numeric",
                  month: "long",
                })}
                {event.all_day
                  ? " · dia todo"
                  : ` · ${timeOf(start)}–${timeOf(end)}`}
              </dd>
            </div>
            {event.location && (
              <div>
                <dt>Onde</dt>
                <dd>{event.location}</dd>
              </div>
            )}
            {event.description && (
              <div>
                <dt>Descrição</dt>
                <dd>{event.description}</dd>
              </div>
            )}
          </dl>
          <div className="button-row">
            {event.html_link && (
              <a
                className="button-link primary sm"
                href={event.html_link}
                target="_blank"
                rel="noreferrer"
              >
                Abrir no Google Agenda
              </a>
            )}
            <button type="button" className="ghost sm" onClick={onClose}>
              Fechar
            </button>
          </div>
        </div>
      </dialog>
    );
  }

  return (
    <dialog ref={dialogRef} className="modal agenda-modal" onCancel={onClose}>
      <form
        onSubmit={(submit) => {
          submit.preventDefault();
          if (title.trim()) void onSave(input());
        }}
      >
        <header>
          <div>
            <span className="eyebrow">
              {event ? "Editar compromisso" : "Novo compromisso"}
            </span>
            <h2>{event ? event.title : "Agendar"}</h2>
          </div>
          <button
            type="button"
            className="icon ghost"
            onClick={onClose}
            aria-label="Fechar"
          >
            <X size={20} />
          </button>
        </header>
        <label className="field">
          Título
          <input
            autoFocus
            required
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Ex.: Ligação com o cliente"
          />
        </label>
        <div className="form-grid">
          <label className="field">
            Data
            <input
              type="date"
              required
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
          <label className="field">
            Frente
            <select
              aria-label="Frente do compromisso"
              value={frontId}
              onChange={(e) => setFrontId(e.target.value)}
            >
              <option value="">Sem frente</option>
              {allFronts(settings).map((front) => (
                <option key={front.id} value={front.id}>
                  {front.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={allDay}
            onChange={(e) => setAllDay(e.target.checked)}
          />
          Dia todo
        </label>
        {!allDay && (
          <div className="form-grid">
            <label className="field">
              Início
              <input
                type="time"
                required
                step={900}
                value={startTime}
                onChange={(e) => setStartTime(e.target.value)}
              />
            </label>
            <label className="field">
              Fim
              <input
                type="time"
                required
                step={900}
                value={endTime}
                onChange={(e) => setEndTime(e.target.value)}
              />
            </label>
          </div>
        )}
        <div className="form-grid">
          <label className="field">
            Local
            <input
              maxLength={200}
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder="Vídeo, cliente, casa…"
            />
          </label>
          <label className="field">
            Lembrete
            <select
              aria-label="Lembrete"
              value={reminder}
              onChange={(e) => setReminder(e.target.value)}
            >
              <option value="">Sem lembrete</option>
              <option value="0">Na hora</option>
              <option value="15">15 min antes</option>
              <option value="30">30 min antes</option>
              <option value="60">1h antes</option>
              <option value="1440">1 dia antes</option>
            </select>
          </label>
        </div>
        <label className="field">
          Descrição
          <textarea
            rows={3}
            maxLength={2000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="O que levar, pauta, links…"
          />
        </label>
        {invite && (
          <div className="agenda-invite" aria-label="Convite por e-mail">
            <strong>Convite pronto — você envia, o Monitor não envia sozinho.</strong>
            <label className="field">
              Assunto
              <input readOnly value={invite.subject} />
            </label>
            <label className="field">
              Texto
              <textarea readOnly rows={5} value={invite.body} />
            </label>
            <div className="button-row">
              <a className="button-link primary sm" href={invite.mailto}>
                <Mail size={15} aria-hidden /> Abrir no e-mail
              </a>
              <button
                type="button"
                className="sm"
                onClick={() => void copy(`${invite.subject}\n\n${invite.body}`, "Texto do convite")}
              >
                <Copy size={15} aria-hidden /> Copiar texto
              </button>
              <button type="button" className="sm" onClick={downloadIcs}>
                <Download size={15} aria-hidden /> Baixar .ics
              </button>
              <button
                type="button"
                className="sm"
                onClick={() => void copy(invite.ics, "Arquivo .ics")}
              >
                <Copy size={15} aria-hidden /> Copiar .ics
              </button>
              {copied && <span className="badge success">{copied} copiado</span>}
            </div>
          </div>
        )}
        <footer className="agenda-modal-foot">
          {event && (
            <div className="button-row">
              <button
                type="button"
                className="sm"
                disabled={working}
                onClick={() => void onComplete()}
              >
                <Check size={15} aria-hidden /> Concluir
              </button>
              <button
                type="button"
                className="sm"
                disabled={working}
                onClick={() => void onDuplicate()}
              >
                <Copy size={15} aria-hidden /> Duplicar
              </button>
              <button
                type="button"
                className="sm danger"
                disabled={working}
                onClick={() => void onDelete()}
              >
                <Trash2 size={15} aria-hidden /> Excluir
              </button>
            </div>
          )}
          <div className="button-row">
            <button
              type="button"
              className="sm"
              disabled={!title.trim()}
              onClick={() => void onInvite(input()).then(setInvite)}
            >
              <Mail size={15} aria-hidden /> Enviar por e-mail
            </button>
            <button type="button" className="ghost sm" onClick={onClose}>
              Cancelar
            </button>
            <button className="primary sm" disabled={working || !title.trim()}>
              <CalendarDays size={15} aria-hidden />
              {event ? "Salvar" : "Agendar"}
            </button>
          </div>
        </footer>
      </form>
    </dialog>
  );
}
