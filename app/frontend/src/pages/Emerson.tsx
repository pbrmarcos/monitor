import { useEffect, useRef, useState } from "react";
import {
  CalendarPlus,
  Check,
  Copy,
  ListTodo,
  Mail,
  MessagesSquare,
  Mic,
  Pencil,
  RefreshCw,
  Send,
  Sparkles,
  Square,
  Volume2,
  Workflow,
  X,
} from "lucide-react";
import {
  acceptEmersonSuggestion,
  api,
  applyAnswerAction,
  dismissEmersonSuggestion,
  emersonAsk,
  emersonSuggestionFeedback,
  importanceLabels,
  type EmailDraft,
  type EmersonAnswerAction,
  type EmersonPanel,
  type EmersonQuestion,
  type EmersonSuggestion,
  type EmersonSuggestionEdits,
  type Importance,
} from "../api";
import { demoEmersonPanel, demoPersonalFronts } from "../demo";
import type { Monitor } from "../store";
import { Callout, Empty, frontLabel, Panel } from "../ui";
import emersonAvatar from "../assets/emerson-avatar.svg";
import {
  emersonAvatarGifs,
  type EmersonAvatarState,
} from "../assets/emerson-avatar-gifs";

export type { EmersonAvatarState };
import { useDictation } from "./Composer";

/** Lê a resposta em voz alta com a voz do sistema, quando o WebView oferece. */
export function speak(text: string) {
  try {
    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "pt-BR";
    const voice = window.speechSynthesis
      .getVoices()
      .find((v) => v.lang.toLowerCase().startsWith("pt"));
    if (voice) utterance.voice = voice;
    window.speechSynthesis.speak(utterance);
  } catch {
    /* sem voz disponível: a resposta continua em texto */
  }
}

export function ListenButton({ text }: { text: string }) {
  if (typeof window === "undefined" || !("speechSynthesis" in window))
    return null;
  return (
    <button type="button" className="ghost sm" onClick={() => speak(text)}>
      <Volume2 size={16} aria-hidden /> Ouvir
    </button>
  );
}

/** Respeita quem prefere menos movimento: avatar parado, sem GIF. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () =>
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(query.matches);
    query.addEventListener?.("change", onChange);
    return () => query.removeEventListener?.("change", onChange);
  }, []);
  return reduced;
}

/**
 * Avatar animado do Emerson, com as mesmas expressões do Muse.
 * Em tamanho pequeno (cards, lista da conversa) use animated={false}
 * para não distrair; com prefers-reduced-motion, sempre o SVG estático.
 */
export function EmersonAvatar({
  size = 40,
  state = "idle",
  animated = true,
}: {
  size?: number;
  state?: EmersonAvatarState;
  animated?: boolean;
}) {
  const reducedMotion = usePrefersReducedMotion();
  const showGif = animated && !reducedMotion;
  return (
    <img
      key={showGif ? state : "static"}
      className="emerson-avatar"
      data-avatar-state={showGif ? state : "static"}
      src={showGif ? emersonAvatarGifs[state] : emersonAvatar}
      alt="Emerson"
      width={size}
      height={size}
      draggable={false}
    />
  );
}

/**
 * Prioridade das expressões: comemorar > fazendo algo novo > acordando >
 * trabalhando (sincronizando ou pergunta na fila) > olhando para os lados.
 */
export function deriveAvatarState(input: {
  waking: boolean;
  transient: EmersonAvatarState | null;
  working: boolean;
  pendingQuestion: boolean;
}): EmersonAvatarState {
  if (input.transient) return input.transient;
  if (input.waking) return "waking";
  if (input.working || input.pendingQuestion) return "working";
  return "idle";
}

const urgencyLabel: Record<string, string> = {
  alta: "Alta",
  normal: "Normal",
  baixa: "Baixa",
};
export const questionStatusLabel: Record<string, string> = {
  na_fila_local: "Guardada neste PC",
  aguardando_envio: "Na fila de envio",
  aguardando_resposta: "Aguardando o Emerson",
  respondida: "Respondida",
};
const areaLabel: Record<string, string> = {
  pessoal: "Pessoal",
  profissional: "Profissional",
  ambos: "Pessoal e profissional",
};
export const when = (iso: string | null | undefined) =>
  iso
    ? new Date(iso).toLocaleString("pt-BR", {
        dateStyle: "short",
        timeStyle: "short",
      })
    : "";

/** Resultado devolvido pelo backend pode vir texto ou objeto; lê sem quebrar. */
export function resultText(
  result: string | Record<string, unknown> | null | undefined,
): string {
  if (!result) return "";
  if (typeof result === "string") return result;
  for (const key of ["message", "text", "title", "detail"]) {
    const value = result[key];
    if (typeof value === "string" && value) return value;
  }
  const label = typeof result.label === "string" ? result.label : "";
  const byKind: Record<string, string> = {
    compromisso: "Compromisso na sua agenda",
    add_event: "Compromisso na sua agenda",
    update_event: "Compromisso atualizado",
    demanda: "Demanda criada no Kanban",
    create_demand: "Demanda criada no Kanban",
    tarefa: "Tarefa registrada",
    create_task: "Tarefa registrada",
    email: "Rascunho pronto para você revisar e enviar",
    feedback: "Resposta registrada",
    ambos: "Compromisso e demanda criados",
  };
  const prefix = byKind[String(result.kind ?? "")];
  if (prefix) return label && result.kind !== "email" ? `${prefix}: ${label}` : prefix;
  return label || "Feito.";
}

export function freshness(panel: EmersonPanel | null): string {
  if (!panel?.briefing) return "";
  const published = Date.parse(panel.briefing.published_at);
  const minutes = Math.max(0, Math.round((Date.now() - published) / 60000));
  const ago =
    minutes < 60
      ? `há ${minutes} min`
      : `há ${Math.floor(minutes / 60)}h${String(minutes % 60).padStart(2, "0")}`;
  if (!panel.next_expected_at) return `Atualizado ${ago}`;
  const next = Date.parse(panel.next_expected_at);
  const remaining = Math.round((next - Date.now()) / 60000);
  if (remaining <= 0)
    return `Atualizado ${ago} · próxima atualização atrasada (cadência de ${panel.cadence_hours}h)`;
  const inLabel =
    remaining < 60
      ? `em ${remaining} min`
      : `em ${Math.floor(remaining / 60)}h${String(remaining % 60).padStart(2, "0")}`;
  return `Atualizado ${ago} · próxima atualização ${inLabel}`;
}

export type AcceptOutcome = { resultText?: string; draft?: EmailDraft };

export function useEmerson(m: Monitor, enabled = true) {
  const [panel, setPanel] = useState<EmersonPanel | null>(() =>
    enabled && m.preview ? demoEmersonPanel() : null,
  );
  const [working, setWorking] = useState(false);
  const [waking, setWaking] = useState(true);
  const [transient, setTransient] = useState<EmersonAvatarState | null>(null);
  const transientTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  /** Expressão passageira (making/milestone) por alguns segundos. */
  function flash(state: EmersonAvatarState, seconds = 5) {
    setTransient(state);
    if (transientTimer.current) clearTimeout(transientTimer.current);
    transientTimer.current = setTimeout(
      () => setTransient(null),
      seconds * 1000,
    );
  }
  const celebrate = () => flash("milestone");
  useEffect(() => {
    const timer = setTimeout(() => setWaking(false), 5000);
    return () => {
      clearTimeout(timer);
      if (transientTimer.current) clearTimeout(transientTimer.current);
    };
  }, []);
  // Novidades depois da primeira carga mudam a expressão: briefing ou
  // sugestão nova = making; resposta que chega = milestone.
  const seenRef = useRef<{
    briefingId: string | null;
    suggestions: Set<string>;
    answered: Set<string>;
  } | null>(null);
  useEffect(() => {
    if (!panel) return;
    const briefingId = panel.briefing?.briefing_id ?? null;
    const suggestions = new Set(panel.suggestions.map((s) => s.suggestion_id));
    const answered = new Set(
      panel.questions.filter((q) => q.answer).map((q) => q.question_id),
    );
    const seen = seenRef.current;
    seenRef.current = { briefingId, suggestions, answered };
    if (!seen) return;
    if ([...answered].some((id) => !seen.answered.has(id))) {
      flash("milestone");
    } else if (
      (briefingId && briefingId !== seen.briefingId) ||
      [...suggestions].some((id) => !seen.suggestions.has(id))
    ) {
      flash("making");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [panel]);
  async function refresh() {
    if (!enabled || !m.connected || m.preview) return;
    try {
      setPanel(await api<EmersonPanel>("/emerson"));
    } catch (e) {
      m.fail(e);
    }
  }
  const pendingRef = useRef(false);
  pendingRef.current = (panel?.questions ?? []).some(
    (q) => q.status !== "respondida",
  );
  useEffect(() => {
    void refresh();
    // Com pergunta na fila, sincroniza com o relay a cada 15s para a
    // resposta aparecer logo depois de publicada; sem fila, a cada 30s.
    if (!enabled) return;
    const timer = setInterval(() => {
      if (m.preview) return;
      if (pendingRef.current) {
        void api("/emerson/sync", "POST")
          .catch(() => {})
          .then(() => refresh());
      } else {
        void refresh();
      }
    }, 15000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.connected, m.preview]);
  async function action(work: () => Promise<unknown>, notice: string) {
    setWorking(true);
    try {
      await work();
      await refresh();
      await m.refreshDemands();
      m.setNotice(notice);
      return true;
    } catch (e) {
      m.fail(e);
      return false;
    } finally {
      setWorking(false);
    }
  }

  /**
   * Perguntar nunca é bloqueado. Sem ponte, a pergunta entra na fila
   * local e envia sozinha quando a ponte for ligada.
   */
  async function ask(text: string, context?: string): Promise<boolean> {
    const clean = text.trim();
    if (!clean) return false;
    if (m.preview) {
      setPanel((old) =>
        old
          ? {
              ...old,
              questions: [
                {
                  id: Date.now(),
                  question_id: `demo-${Date.now()}`,
                  text: clean,
                  answer: null,
                  status: "na_fila_local",
                  created_at: new Date().toISOString(),
                  answered_at: null,
                  answer_actions: [],
                },
                ...old.questions,
              ],
            }
          : old,
      );
      m.setNotice(
        "Pergunta guardada neste PC — envia sozinha quando a ponte for ligada.",
      );
      return true;
    }
    setWorking(true);
    try {
      const question = await emersonAsk(clean, context);
      await refresh();
      m.setNotice(
        question?.status === "na_fila_local" || !panel?.configured
          ? "Pergunta guardada neste PC — envia sozinha quando a ponte for ligada."
          : "Pergunta enviada ao Emerson.",
      );
      return true;
    } catch (e) {
      m.fail(e);
      return false;
    } finally {
      setWorking(false);
    }
  }

  async function accept(
    item: EmersonSuggestion,
    edits?: EmersonSuggestionEdits,
  ): Promise<AcceptOutcome | null> {
    const draftFromItem = (): EmailDraft | undefined =>
      item.kind === "email"
        ? (item.draft ?? {
            to: item.email_to ?? "",
            subject: item.email_subject ?? item.title,
            body: item.email_body ?? "",
            mailto: `mailto:${encodeURIComponent(item.email_to ?? "")}?subject=${encodeURIComponent(item.email_subject ?? item.title)}&body=${encodeURIComponent(item.email_body ?? "")}`,
          })
        : undefined;
    if (m.preview) {
      const outcome: AcceptOutcome = {
        resultText:
          item.kind === "email"
            ? "Rascunho pronto para você revisar e enviar."
            : item.kind === "demanda"
              ? `Demanda criada no Kanban: ${edits?.title ?? item.title}`
              : item.kind === "compromisso" || item.kind === "ambos"
                ? `Compromisso na sua agenda: ${edits?.title ?? item.title}`
                : `Registrado: ${edits?.title ?? item.title}`,
        draft: draftFromItem(),
      };
      setPanel((old) =>
        old
          ? {
              ...old,
              suggestions: old.suggestions.map((s) =>
                s.id === item.id
                  ? { ...s, status: "aceita", result: outcome.resultText }
                  : s,
              ),
            }
          : old,
      );
      celebrate();
      m.setNotice(outcome.resultText ?? "Sugestão aceita.");
      return outcome;
    }
    setWorking(true);
    try {
      const response = await acceptEmersonSuggestion(item.id, edits);
      await refresh();
      await m.refreshDemands();
      const draft =
        response?.draft ??
        (response?.mailto || response?.subject
          ? {
              to: response.to ?? item.email_to ?? "",
              subject: response.subject ?? item.email_subject ?? item.title,
              body: response.body ?? item.email_body ?? "",
              mailto: response.mailto ?? draftFromItem()?.mailto ?? "",
            }
          : draftFromItem());
      const outcome: AcceptOutcome = {
        resultText:
          resultText(response?.result) ||
          (item.kind === "email"
            ? "Rascunho pronto para você revisar e enviar."
            : "Sugestão aceita."),
        draft,
      };
      celebrate();
      m.setNotice(outcome.resultText ?? "Sugestão aceita.");
      return outcome;
    } catch (e) {
      m.fail(e);
      return null;
    } finally {
      setWorking(false);
    }
  }

  async function dismiss(item: EmersonSuggestion) {
    if (m.preview) {
      setPanel((old) =>
        old
          ? {
              ...old,
              suggestions: old.suggestions.map((s) =>
                s.id === item.id ? { ...s, status: "recusada" } : s,
              ),
            }
          : old,
      );
      m.setNotice("Sugestão recusada.");
      return;
    }
    await action(
      () => dismissEmersonSuggestion(item.id),
      "Sugestão recusada.",
    );
  }

  async function feedback(item: EmersonSuggestion, text: string) {
    if (m.preview) {
      setPanel((old) =>
        old
          ? {
              ...old,
              suggestions: old.suggestions.map((s) =>
                s.id === item.id
                  ? {
                      ...s,
                      status: "aceita",
                      result: "Resposta registrada. O Emerson usa isso no próximo passo.",
                    }
                  : s,
              ),
            }
          : old,
      );
      m.setNotice("Resposta registrada para o Emerson.");
      return true;
    }
    return action(
      () => emersonSuggestionFeedback(item.id, text),
      "Resposta registrada para o Emerson.",
    );
  }

  async function applyAction(
    question: EmersonQuestion,
    answerAction: EmersonAnswerAction,
  ): Promise<string | null> {
    if (m.preview) {
      const text = `Aplicado: ${answerAction.label}`;
      setPanel((old) =>
        old
          ? {
              ...old,
              questions: old.questions.map((q) =>
                q.id === question.id
                  ? {
                      ...q,
                      answer_actions: (q.answer_actions ?? []).map((a) =>
                        a.id === answerAction.id
                          ? { ...a, applied: true, result: text }
                          : a,
                      ),
                    }
                  : q,
              ),
            }
          : old,
      );
      celebrate();
      m.setNotice(text);
      return text;
    }
    setWorking(true);
    try {
      const response = await applyAnswerAction(question.id, answerAction.id);
      await refresh();
      await m.refreshDemands();
      const text =
        resultText(response?.result) || `Aplicado: ${answerAction.label}`;
      celebrate();
      m.setNotice(text);
      return text;
    } catch (e) {
      m.fail(e);
      return null;
    } finally {
      setWorking(false);
    }
  }

  const avatarState = deriveAvatarState({
    waking,
    transient,
    working,
    pendingQuestion: pendingRef.current,
  });
  return {
    panel,
    setPanel,
    working,
    refresh,
    action,
    ask,
    accept,
    dismiss,
    feedback,
    applyAction,
    avatarState,
    celebrate,
  };
}
export type EmersonState = ReturnType<typeof useEmerson>;

/**
 * Campo de pergunta texto + áudio. Nunca fica cinza por falta de ponte:
 * só desabilita enquanto envia/transcreve (e o Enviar, com texto vazio).
 */
export function QuestionComposer({
  m,
  configured,
  onAsk,
  compact = false,
  placeholder = "Perguntar ao Emerson…",
  submitLabel = "Enviar",
}: {
  m: Monitor;
  configured: boolean;
  onAsk: (text: string) => Promise<boolean>;
  compact?: boolean;
  placeholder?: string;
  submitLabel?: string;
}) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const dictation = useDictation(
    (spoken) =>
      setText((old) =>
        `${old.trim() ? `${old.trim()} ` : ""}${spoken}`.slice(0, 4000),
      ),
    (message) => m.fail(new Error(message)),
  );
  const busy = sending || dictation.phase === "transcribing";
  return (
    <form
      className={compact ? "emerson-composer compact" : "emerson-composer"}
      onSubmit={(e) => {
        e.preventDefault();
        if (!text.trim() || sending) return;
        setSending(true);
        void onAsk(text)
          .then((ok) => ok && setText(""))
          .finally(() => setSending(false));
      }}
    >
      {compact ? (
        <input
          aria-label="Perguntar ao Emerson"
          maxLength={4000}
          placeholder={placeholder}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      ) : (
        <label className="field">
          Sua pergunta
          <textarea
            maxLength={4000}
            rows={3}
            placeholder={placeholder}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
      )}
      <div className="emerson-composer-actions">
        <button
          type="button"
          aria-label={
            dictation.phase === "recording"
              ? "Parar gravação"
              : "Perguntar por áudio"
          }
          disabled={busy}
          onClick={() =>
            dictation.phase === "recording"
              ? dictation.stop()
              : void dictation.start()
          }
        >
          {dictation.phase === "recording" ? (
            <Square size={16} aria-hidden />
          ) : (
            <Mic size={16} aria-hidden />
          )}
          {dictation.phase === "recording"
            ? `Parar e transcrever (${dictation.seconds}s)`
            : dictation.phase === "transcribing"
              ? "Transcrevendo no computador…"
              : "Áudio"}
        </button>
        <button
          className="primary"
          disabled={sending || dictation.phase === "transcribing" || !text.trim()}
        >
          <Send size={16} aria-hidden />
          {sending ? "Guardando…" : submitLabel}
        </button>
      </div>
      {!configured && (
        <p className="emerson-queue-hint" role="status">
          A ponte ainda não está ligada: sua pergunta fica guardada neste PC
          e envia sozinha quando a ponte for ligada. Pode perguntar agora.
        </p>
      )}
    </form>
  );
}

/** Passo a passo curto, sem jargão, reaproveitando a configuração do relay. */
export function BridgePanel({
  m,
  onConnected,
}: {
  m: Monitor;
  onConnected?: () => void;
}) {
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  const [hasToken, setHasToken] = useState(false);
  const [working, setWorking] = useState(false);
  useEffect(() => {
    if (!m.connected || m.preview) return;
    api<{ url: string; has_token: boolean }>("/relay")
      .then((config) => {
        setUrl(config.url ?? "");
        setHasToken(!!config.has_token);
      })
      .catch(() => {});
  }, [m.connected, m.preview]);
  return (
    <section className="bridge-panel" aria-label="Ligar a ponte com o Emerson">
      <h3>Ligar a ponte com o Emerson</h3>
      <p>
        A ponte é o endereço do seu servidor (o relay no VPS). Com ela ligada,
        as perguntas guardadas aqui são enviadas e as respostas e prioridades
        do Emerson chegam sozinhas. Sem ela, nada se perde: fica tudo neste
        PC, na fila.
      </p>
      <ol className="bridge-steps">
        <li>
          Cole abaixo o <strong>endereço do relay</strong> (começa com{" "}
          <code>https://</code>).
        </li>
        <li>
          Cole o <strong>token do aplicativo</strong> — a senha longa que você
          definiu no servidor. Ele fica guardado no Windows, nunca aparece na
          tela depois de salvo.
        </li>
        <li>
          Clique em <strong>Ligar a ponte</strong>. As perguntas da fila são
          enviadas na hora.
        </li>
      </ol>
      <form
        className="bridge-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (m.preview) return;
          setWorking(true);
          void (async () => {
            try {
              await api("/relay", "PUT", {
                url: url.trim(),
                ...(token ? { token } : {}),
              });
              setToken("");
              await api("/emerson/sync", "POST").catch(() => {});
              m.setNotice(
                "Ponte ligada. As perguntas guardadas foram enviadas.",
              );
              onConnected?.();
            } catch (error) {
              m.fail(error);
            } finally {
              setWorking(false);
            }
          })();
        }}
      >
        <label className="field">
          Endereço do relay
          <input
            type="url"
            required
            placeholder="https://relay.seudominio.com.br"
            value={url}
            disabled={m.preview}
            onChange={(e) => setUrl(e.target.value)}
          />
        </label>
        <label className="field">
          Token do aplicativo
          <input
            type="password"
            autoComplete="new-password"
            minLength={32}
            maxLength={500}
            required={!hasToken}
            disabled={m.preview}
            placeholder={
              hasToken
                ? "Já guardado no Windows; deixe vazio para manter"
                : "Cole aqui a senha longa do servidor"
            }
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
        </label>
        <button className="primary" disabled={working || m.preview}>
          {m.preview ? "Na demonstração a ponte fica desligada" : "Ligar a ponte"}
        </button>
      </form>
      <small>
        Os outros tokens (de cada site e do Emerson) ficam só no servidor —
        aqui você cola apenas o endereço e o token do aplicativo. A mesma
        configuração aparece em Sites → Formulários.
      </small>
    </section>
  );
}

const kindMeta: Record<
  string,
  { label: string; icon: typeof Sparkles; accept: string }
> = {
  compromisso: {
    label: "Compromisso",
    icon: CalendarPlus,
    accept: "Agendar",
  },
  demanda: { label: "Demanda no Kanban", icon: Workflow, accept: "Criar demanda" },
  tarefa: { label: "Tarefa", icon: ListTodo, accept: "Aceitar" },
  email: { label: "Rascunho de e-mail", icon: Mail, accept: "Preparar rascunho" },
  feedback: { label: "Feedback", icon: MessagesSquare, accept: "Responder" },
  ambos: {
    label: "Compromisso + demanda",
    icon: Sparkles,
    accept: "Aceitar os dois",
  },
};
const frontOptions = () => [
  ...[1, 2, 3, 4].map((id) => ({ id, name: frontLabel(id) })),
  ...demoPersonalFronts.map((f) => ({ id: f.id, name: f.name })),
];
const frontName = (id: number | null) =>
  id ? (frontOptions().find((f) => f.id === id)?.name ?? frontLabel(id)) : "";
const localInput = (iso: string | null | undefined) => {
  const date = iso ? new Date(iso) : new Date(Date.now() + 3600000);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
};

/** Card de decisão do concierge: porquê visível, aceitar/editar/recusar. */
export function SuggestionCard({
  m,
  item,
  working,
  onAccept,
  onDismiss,
  onFeedback,
}: {
  m?: Monitor;
  item: EmersonSuggestion;
  working: boolean;
  onAccept: (
    edits?: EmersonSuggestionEdits,
  ) => Promise<AcceptOutcome | null> | AcceptOutcome | null | void;
  onDismiss: () => void;
  onFeedback?: (text: string) => Promise<boolean> | boolean | void;
}) {
  const meta = kindMeta[item.kind] ?? {
    label: "Sugestão",
    icon: Sparkles,
    accept: "Aceitar",
  };
  const Icon = meta.icon;
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(item.title);
  const [startsAt, setStartsAt] = useState(localInput(item.starts_at));
  const [frontId, setFrontId] = useState(
    item.front_id ? String(item.front_id) : "",
  );
  const [reply, setReply] = useState("");
  const [outcome, setOutcome] = useState<AcceptOutcome | null>(null);
  const [copied, setCopied] = useState(false);
  const dictation = useDictation(
    (spoken) =>
      setReply((old) => `${old.trim() ? `${old.trim()} ` : ""}${spoken}`),
    (message) => m?.fail(new Error(message)),
  );
  const pending = item.status === "pendente";
  const showWhen = ["compromisso", "ambos", "tarefa"].includes(item.kind);

  async function accept(withEdits: boolean) {
    const edits: EmersonSuggestionEdits | undefined = withEdits
      ? {
          title: title.trim() || item.title,
          ...(showWhen && startsAt
            ? { starts_at: new Date(startsAt).toISOString() }
            : {}),
          ...(frontId ? { front_id: Number(frontId) } : {}),
        }
      : undefined;
    const result = await onAccept(edits);
    if (result) setOutcome(result);
    setEditing(false);
  }
  async function copyDraft(draft: EmailDraft) {
    const text = `Para: ${draft.to}\nAssunto: ${draft.subject}\n\n${draft.body}`;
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
    setCopied(true);
  }

  return (
    <article className={`emerson-suggestion kind-${item.kind}`}>
      <div className="emerson-suggestion-head">
        <span className="emerson-kind-icon" aria-hidden>
          <Icon size={17} />
        </span>
        <div>
          <strong>{item.title}</strong>
          <small>
            {meta.label}
            {item.area ? ` · ${areaLabel[item.area] ?? item.area}` : ""}
            {item.front_id ? ` · ${frontName(item.front_id)}` : ""}
            {item.starts_at ? ` · ${when(item.starts_at)}` : ""}
          </small>
        </div>
        <span className="badge ai">Emerson sugere</span>
      </div>
      {item.detail && <p>{item.detail}</p>}
      {item.kind === "email" && pending && (item.email_subject || item.email_body) && (
        <div className="emerson-draft-preview">
          <small>
            Para: {item.email_to || "—"} · Assunto:{" "}
            {item.email_subject || item.title}
          </small>
          {item.email_body && <p>{item.email_body}</p>}
          <small>Você revisa e envia; o Monitor nunca envia sozinho.</small>
        </div>
      )}
      {pending && item.kind === "feedback" && (
        <form
          className="emerson-feedback"
          onSubmit={(e) => {
            e.preventDefault();
            if (reply.trim()) void onFeedback?.(reply.trim());
          }}
        >
          <label className="field">
            Sua resposta rápida
            <textarea
              rows={2}
              maxLength={2000}
              placeholder="Conta em uma ou duas frases como foi…"
              value={reply}
              onChange={(e) => setReply(e.target.value)}
            />
          </label>
          <div className="button-row">
            <button
              type="button"
              className="sm"
              aria-label={
                dictation.phase === "recording"
                  ? "Parar gravação"
                  : "Responder por áudio"
              }
              disabled={working || dictation.phase === "transcribing"}
              onClick={() =>
                dictation.phase === "recording"
                  ? dictation.stop()
                  : void dictation.start()
              }
            >
              {dictation.phase === "recording" ? (
                <Square size={15} aria-hidden />
              ) : (
                <Mic size={15} aria-hidden />
              )}
              {dictation.phase === "recording"
                ? `Parar (${dictation.seconds}s)`
                : dictation.phase === "transcribing"
                  ? "Transcrevendo…"
                  : "Áudio"}
            </button>
            <button
              className="primary sm"
              disabled={working || !reply.trim()}
            >
              <Send size={15} aria-hidden /> Enviar resposta
            </button>
            <button
              type="button"
              className="ghost sm"
              disabled={working}
              onClick={onDismiss}
            >
              <X size={15} aria-hidden /> Agora não
            </button>
          </div>
        </form>
      )}
      {pending && item.kind !== "feedback" && !editing && (
        <div className="button-row">
          <button
            className="primary sm"
            disabled={working}
            onClick={() => void accept(false)}
          >
            <Check size={16} aria-hidden /> Aceitar
          </button>
          <button
            className="sm"
            disabled={working}
            onClick={() => setEditing(true)}
          >
            <Pencil size={15} aria-hidden /> Editar
          </button>
          <button
            className="ghost sm"
            disabled={working}
            onClick={onDismiss}
          >
            <X size={16} aria-hidden /> Recusar
          </button>
          <span className="emerson-accept-hint">{meta.accept}</span>
        </div>
      )}
      {pending && editing && (
        <form
          className="emerson-edit"
          onSubmit={(e) => {
            e.preventDefault();
            void accept(true);
          }}
        >
          <label className="field">
            Título
            <input
              value={title}
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          {showWhen && (
            <label className="field">
              Quando
              <input
                type="datetime-local"
                value={startsAt}
                onChange={(e) => setStartsAt(e.target.value)}
              />
            </label>
          )}
          <label className="field">
            Frente
            <select
              aria-label="Frente da sugestão"
              value={frontId}
              onChange={(e) => setFrontId(e.target.value)}
            >
              <option value="">Sem frente</option>
              {frontOptions().map((front) => (
                <option key={front.id} value={front.id}>
                  {front.name}
                </option>
              ))}
            </select>
          </label>
          <div className="button-row">
            <button className="primary sm" disabled={working || !title.trim()}>
              <Check size={15} aria-hidden /> Aceitar com ajustes
            </button>
            <button
              type="button"
              className="ghost sm"
              onClick={() => setEditing(false)}
            >
              Voltar
            </button>
          </div>
        </form>
      )}
      {!pending && (
        <div className="emerson-outcome">
          <span
            className={`badge${item.status === "aceita" ? " success" : ""}`}
          >
            {item.status === "aceita"
              ? resultText(item.result) || outcome?.resultText || "Aceita"
              : "Recusada"}
          </span>
          {outcome?.draft && (
            <div className="button-row">
              <a className="button-link primary sm" href={outcome.draft.mailto}>
                <Mail size={15} aria-hidden /> Abrir no e-mail
              </a>
              <button
                type="button"
                className="sm"
                onClick={() => void copyDraft(outcome.draft!)}
              >
                <Copy size={15} aria-hidden />
                {copied ? "Rascunho copiado" : "Copiar rascunho"}
              </button>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

/** Botões que a resposta do Emerson oferece, com resultado ao aplicar. */
export function AnswerActions({
  question,
  working,
  onApply,
}: {
  question: EmersonQuestion;
  working: boolean;
  onApply: (
    action: EmersonAnswerAction,
  ) => Promise<string | null> | string | null | void;
}) {
  const [results, setResults] = useState<Record<string, string>>({});
  const actions = question.answer_actions ?? [];
  if (!actions.length) return null;
  return (
    <div className="emerson-answer-actions">
      {actions.map((action) => {
        const applied = action.applied || results[String(action.id)];
        return applied ? (
          <span key={action.id} className="badge success">
            <Check size={13} aria-hidden />
            {results[String(action.id)] ||
              resultText(action.result) ||
              `Aplicado: ${action.label}`}
          </span>
        ) : (
          <button
            key={action.id}
            type="button"
            className="sm"
            disabled={working}
            onClick={() =>
              void Promise.resolve(onApply(action)).then((text) => {
                if (text)
                  setResults((old) => ({ ...old, [String(action.id)]: text }));
              })
            }
          >
            <Sparkles size={15} aria-hidden /> {action.label}
            {action.starts_at ? ` · ${when(action.starts_at)}` : ""}
          </button>
        );
      })}
    </div>
  );
}

export function QuestionCard({
  question,
  working,
  onApply,
}: {
  question: EmersonQuestion;
  working: boolean;
  onApply: (
    question: EmersonQuestion,
    action: EmersonAnswerAction,
  ) => Promise<string | null>;
}) {
  return (
    <article className="emerson-question">
      <div className="split">
        <strong>{question.text}</strong>
        <span
          className={`badge${question.status === "respondida" ? " success" : question.status === "na_fila_local" ? " warning" : ""}`}
        >
          {questionStatusLabel[question.status] ?? question.status}
        </span>
      </div>
      <small>{when(question.created_at)}</small>
      {question.status === "na_fila_local" && (
        <p className="emerson-queue-hint">
          Guardada neste PC — envia sozinha quando a ponte for ligada.
        </p>
      )}
      {question.answer && (
        <div className="emerson-answer">
          <EmersonAvatar size={32} animated={false} />
          <div>
            <p>{question.answer}</p>
            <div className="button-row">
              <ListenButton text={question.answer} />
            </div>
            <AnswerActions
              question={question}
              working={working}
              onApply={(action) => onApply(question, action)}
            />
          </div>
        </div>
      )}
    </article>
  );
}

function BriefingBody({
  panel,
  limit,
}: {
  panel: EmersonPanel | null;
  limit?: number;
}) {
  const briefing = panel?.briefing;
  if (!briefing)
    return (
      <Empty
        icon={Sparkles}
        text={
          panel?.configured
            ? "Nenhum briefing recebido ainda. Quando o Emerson publicar, ele aparece aqui."
            : "Quando a ponte estiver ligada, o Emerson publica aqui as prioridades explicadas da sua vida pessoal e profissional."
        }
      />
    );
  const priorities = limit
    ? briefing.priorities.slice(0, limit)
    : briefing.priorities;
  return (
    <>
      <div className="split">
        <h3>{briefing.title}</h3>
        <small>{freshness(panel)}</small>
      </div>
      {briefing.summary && <p>{briefing.summary}</p>}
      {priorities.length > 0 && (
        <ol className="emerson-priorities">
          {priorities.map((item, index) => (
            <li key={index}>
              <div className="split">
                <strong>{item.title}</strong>
                <span
                  className={`badge${item.urgency === "alta" ? " warning" : ""}`}
                >
                  {urgencyLabel[item.urgency] ?? item.urgency}
                </span>
              </div>
              {item.area && <small>{item.area}</small>}
              {item.detail && <p>{item.detail}</p>}
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

/**
 * Faixa do Emerson na home: avatar com estado, prioridades resumidas e
 * pergunta texto+áudio sempre ativa. As decisões vão na faixa seguinte.
 */
export function EmersonHome({
  m,
  emerson,
}: {
  m: Monitor;
  emerson?: EmersonState;
}) {
  const own = useEmerson(m, !emerson);
  const state = emerson ?? own;
  const { panel, avatarState } = state;
  const queued = (panel?.questions ?? []).filter(
    (q) => q.status === "na_fila_local",
  ).length;
  const latestAnswer = (panel?.questions ?? []).find((q) => q.answer);
  const priorities = panel?.briefing?.priorities.slice(0, 3) ?? [];
  return (
    <Panel
      title="Emerson"
      className="emerson-strip"
      action={
        <button className="ghost sm" onClick={() => m.setPage("Emerson")}>
          Abrir painel
        </button>
      }
    >
      <div className="emerson-strip-body">
        <div className="emerson-strip-main">
          <div className="emerson-head">
            <EmersonAvatar size={60} state={avatarState} />
            <div>
              <strong>
                {panel?.briefing?.title ?? (panel?.configured ? "Prioridades a caminho." : "Aguardando a ponte.")}
              </strong>
              <small>
                {m.preview
                  ? "Demonstração · dados fictícios"
                  : panel?.configured
                    ? freshness(panel) || panel.status
                    : "Sem ponte ainda: minhas prioridades aparecem aqui quando ela ligar. Perguntas ficam guardadas neste PC."}
              </small>
            </div>
          </div>
          {panel?.briefing?.summary && (
            <p className="emerson-summary">{panel.briefing.summary}</p>
          )}
          {priorities.length > 0 && (
            <ol className="emerson-priorities compact">
              {priorities.map((item, index) => (
                <li key={index}>
                  <strong>{item.title}</strong>
                  {item.detail && <p>{item.detail}</p>}
                </li>
              ))}
            </ol>
          )}
          {latestAnswer && (
            <div className="emerson-answer">
              <EmersonAvatar size={32} animated={false} />
              <div>
                <small>Você perguntou: {latestAnswer.text}</small>
                <p>{latestAnswer.answer}</p>
                <AnswerActions
                  question={latestAnswer}
                  working={state.working}
                  onApply={(action) => state.applyAction(latestAnswer, action)}
                />
              </div>
            </div>
          )}
        </div>
        <div className="emerson-strip-ask">
          <QuestionComposer
            m={m}
            configured={!!panel?.configured}
            onAsk={(text) => state.ask(text)}
            compact
          />
          {queued > 0 && (
            <p className="emerson-queue-hint" role="status">
              {queued}{" "}
              {queued === 1
                ? "pergunta guardada neste PC"
                : "perguntas guardadas neste PC"}{" "}
              — envia sozinha quando a ponte for ligada.{" "}
              <button className="link" onClick={() => m.setPage("Emerson")}>
                Ligar a ponte
              </button>
            </p>
          )}
          {!panel?.configured && queued === 0 && (
            <p className="emerson-queue-hint">
              <button className="link" onClick={() => m.setPage("Emerson")}>
                Ligar a ponte com o Emerson
              </button>{" "}
              para receber respostas e prioridades automaticamente.
            </p>
          )}
        </div>
      </div>
    </Panel>
  );
}

/** Faixa de decisões: ações preparadas para aprovar, editar ou recusar. */
export function EmersonDecisions({
  m,
  emerson,
}: {
  m: Monitor;
  emerson: EmersonState;
}) {
  const { panel, working } = emerson;
  const pending = (panel?.suggestions ?? []).filter(
    (s) => s.status === "pendente",
  );
  const decided = (panel?.suggestions ?? []).filter(
    (s) => s.status !== "pendente",
  );
  if (!pending.length && !decided.length) return null;
  return (
    <Panel
      title="Decisões do Emerson"
      className="decisions-panel"
      action={
        <span className="badge ai">
          <Sparkles size={12} aria-hidden />
          {pending.length
            ? `${pending.length} esperando você`
            : "Tudo decidido"}
        </span>
      }
    >
      <div className="decisions-strip">
        {[...pending.slice(0, 3), ...(pending.length ? [] : decided.slice(0, 2))].map((item) => (
          <SuggestionCard
            key={item.id}
            m={m}
            item={item}
            working={working}
            onAccept={(edits) => emerson.accept(item, edits)}
            onDismiss={() => void emerson.dismiss(item)}
            onFeedback={(text) => emerson.feedback(item, text)}
          />
        ))}
      </div>
    </Panel>
  );
}

export function Emerson({ m }: { m: Monitor }) {
  const emerson = useEmerson(m);
  const { panel, working, action, avatarState } = emerson;
  const cadence = panel?.config?.cadence_hours ?? panel?.cadence_hours ?? 2;
  return (
    <>
      <Panel
        title="Briefing e prioridades do Emerson"
        action={
          <span className="badge ai">
            <Sparkles size={12} aria-hidden /> Emerson
          </span>
        }
      >
        <div className="panel-body">
          <div className="emerson-head">
            <EmersonAvatar size={60} state={avatarState} />
            <div>
              <strong>
                Prioridades explicadas, vida pessoal e profissional.
              </strong>
              <small>
                {m.preview
                  ? "Demonstração · dados fictícios"
                  : freshness(panel) || panel?.status || ""}
              </small>
            </div>
          </div>
          <BriefingBody panel={panel} />
          {!panel?.configured && (
            <BridgePanel m={m} onConnected={() => void emerson.refresh()} />
          )}
          <div className="toolbar">
            <label className="emerson-cadence">
              Atualizar prioridades a cada
              <select
                value={cadence}
                disabled={working || m.preview}
                onChange={(e) =>
                  void action(
                    () =>
                      api("/emerson/config", "PUT", {
                        cadence_hours: Number(e.target.value),
                      }),
                    "Cadência do Emerson salva.",
                  )
                }
              >
                {[1, 2, 3, 4, 6, 12, 24].map((hours) => (
                  <option key={hours} value={hours}>
                    {hours}h
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              disabled={working || m.preview}
              onClick={() =>
                void action(
                  () => api("/emerson/sync", "POST"),
                  panel?.configured
                    ? "Emerson sincronizado."
                    : "Ponte desligada: nada para sincronizar ainda. Suas perguntas seguem guardadas neste PC.",
                )
              }
            >
              <RefreshCw size={16} aria-hidden /> Sincronizar agora
            </button>
          </div>
          <p>
            {panel?.status || "Não configurado"}
            {panel?.last_sync &&
              ` · Última sincronização: ${when(panel.last_sync)}`}
          </p>
        </div>
      </Panel>
      <Panel
        title="Decisões preparadas para você"
        action={<CalendarPlus size={18} aria-hidden />}
      >
        <div className="panel-body">
          {!panel?.suggestions.length && (
            <Empty
              icon={CalendarPlus}
              text="Nenhuma sugestão do Emerson ainda. Quando ele preparar uma ação — compromisso, demanda, tarefa, rascunho de e-mail ou feedback — ela aparece aqui para você aprovar, editar ou recusar."
            />
          )}
          <div className="decisions-grid">
            {panel?.suggestions.map((item) => (
              <SuggestionCard
                key={item.id}
                m={m}
                item={item}
                working={working}
                onAccept={(edits) => emerson.accept(item, edits)}
                onDismiss={() => void emerson.dismiss(item)}
                onFeedback={(text) => emerson.feedback(item, text)}
              />
            ))}
          </div>
        </div>
      </Panel>
      <Panel title="Perguntar ao Emerson">
        <div className="panel-body">
          <p>
            A conversa é assíncrona: a resposta chega em minutos, não em
            segundos — o Emerson responde na vigia periódica dele na nuvem e o
            Monitor avisa quando a resposta chegar. Sem a ponte ligada, a
            pergunta fica guardada neste PC e envia sozinha depois. Por áudio,
            a gravação é transcrita aqui no computador, você revisa o texto e
            só o texto é enviado.
          </p>
          <QuestionComposer
            m={m}
            configured={!!panel?.configured}
            onAsk={(text) => emerson.ask(text)}
            placeholder="Ex.: o que eu priorizo amanhã de manhã?"
            submitLabel="Enviar pergunta"
          />
          {panel && panel.questions.length > 0 && (
            <div>
              {panel.questions.map((question) => (
                <QuestionCard
                  key={question.id}
                  question={question}
                  working={working}
                  onApply={(q, a) => emerson.applyAction(q, a)}
                />
              ))}
            </div>
          )}
        </div>
      </Panel>
      <Panel title="E-mails reanalisados pelo Emerson">
        <div className="panel-body">
          <p>
            A triagem local sinaliza os e-mails; o Emerson reanalisa a
            importância para sua vida pessoal e profissional a partir do
            resumo, sem receber o corpo completo.
          </p>
          {!panel?.email_reviews.length && (
            <Empty
              icon={MessagesSquare}
              text="Nenhuma reanálise recebida ainda."
            />
          )}
          {panel?.email_reviews.map((review) => (
            <article className="emerson-question" key={review.id}>
              <div className="split">
                <strong>{review.subject || "(sem assunto)"}</strong>
                <span className="badge">
                  {review.importance
                    ? (importanceLabels[review.importance as Importance] ??
                      review.importance)
                    : "—"}
                </span>
              </div>
              <small>
                {review.sender}
                {review.area
                  ? ` · ${areaLabel[review.area] ?? review.area}`
                  : ""}
                {review.qwen_importance
                  ? ` · triagem local: ${importanceLabels[review.qwen_importance as Importance] ?? review.qwen_importance}`
                  : ""}
              </small>
              <div className="emerson-answer">
                <EmersonAvatar size={32} animated={false} />
                <p>{review.explanation}</p>
              </div>
            </article>
          ))}
        </div>
      </Panel>
      {panel?.configured && (
        <Panel title="Ponte com o Emerson">
          <div className="panel-body">
            <Callout>
              Ponte ligada. Perguntas, respostas e prioridades passam pelo seu
              relay no VPS; o restante dos seus dados fica neste computador.
            </Callout>
          </div>
        </Panel>
      )}
    </>
  );
}
