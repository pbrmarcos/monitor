import { useEffect, useRef, useState } from "react";
import {
  CalendarPlus,
  Check,
  MessageSquare,
  Mic,
  RefreshCw,
  Square,
  Volume2,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import {
  api,
  importanceLabels,
  type EmersonPanel,
  type EmersonSuggestion,
  type Importance,
} from "../api";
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
const statusLabel: Record<string, string> = {
  aguardando_envio: "Na fila de envio",
  aguardando_resposta: "Aguardando o Emerson",
  respondida: "Respondida",
};
const areaLabel: Record<string, string> = {
  pessoal: "Pessoal",
  profissional: "Profissional",
  ambos: "Pessoal e profissional",
};
export const when = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString("pt-BR", {
        dateStyle: "short",
        timeStyle: "short",
      })
    : "";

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

export function useEmerson(m: Monitor) {
  const [panel, setPanel] = useState<EmersonPanel | null>(null),
    [working, setWorking] = useState(false),
    [waking, setWaking] = useState(true),
    [transient, setTransient] = useState<EmersonAvatarState | null>(null);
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
    if (!m.connected || m.preview) return;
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
    const timer = setInterval(() => {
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
  const avatarState = deriveAvatarState({
    waking,
    transient,
    working,
    pendingQuestion: pendingRef.current,
  });
  return { panel, working, refresh, action, avatarState, celebrate };
}

export function SuggestionCard({
  item,
  working,
  onAccept,
  onDismiss,
}: {
  item: EmersonSuggestion;
  working: boolean;
  onAccept: () => void;
  onDismiss: () => void;
}) {
  return (
    <article className="emerson-suggestion">
      <div className="emerson-suggestion-head">
        <EmersonAvatar size={32} animated={false} />
        <div>
          <strong>{item.title}</strong>
          <small>
            {areaLabel[item.area] ?? item.area}
            {item.front_id ? ` · ${frontLabel(item.front_id)}` : ""}
            {item.starts_at ? ` · ${when(item.starts_at)}` : ""}
          </small>
        </div>
        <span className="badge ai">Emerson sugere</span>
      </div>
      {item.detail && <p>{item.detail}</p>}
      {item.status === "pendente" ? (
        <div className="button-row">
          <button className="primary sm" disabled={working} onClick={onAccept}>
            <Check size={16} aria-hidden /> Aceitar
          </button>
          <button className="ghost sm" disabled={working} onClick={onDismiss}>
            <X size={16} aria-hidden /> Recusar
          </button>
        </div>
      ) : (
        <span className={`badge${item.status === "aceita" ? " success" : ""}`}>
          {item.status === "aceita" ? "Aceita · na sua agenda" : "Recusada"}
        </span>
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
  if (!panel?.configured)
    return (
      <Callout>
        Conecte o relay em Sites → Formulários para o Emerson publicar aqui o
        briefing e as prioridades, atualizados a cada{" "}
        {panel?.cadence_hours ?? 2}
        h. Sem a conexão, nada é enviado e a triagem local continua.
      </Callout>
    );
  if (!briefing)
    return (
      <Empty
        icon={Sparkles}
        text="Nenhum briefing recebido ainda. Quando o Emerson publicar, ele aparece aqui."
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

/** Painel do Emerson na tela inicial: briefing, sugestões e pergunta rápida. */
export function EmersonHome({ m }: { m: Monitor }) {
  const { panel, working, action, avatarState, celebrate } = useEmerson(m);
  const [text, setText] = useState("");
  const dictation = useDictation(
    (spoken) =>
      setText((old) =>
        `${old.trim() ? `${old.trim()} ` : ""}${spoken}`.slice(0, 4000),
      ),
    (message) => m.fail(new Error(message)),
  );
  const pending = (panel?.suggestions ?? []).filter(
    (s) => s.status === "pendente",
  );
  const latestAnswer = (panel?.questions ?? []).find((q) => q.answer);
  return (
    <Panel
      title="Emerson"
      action={
        <button className="ghost sm" onClick={() => m.setPage("Emerson")}>
          Abrir painel
        </button>
      }
    >
      <div className="panel-body">
        <div className="emerson-head">
          <EmersonAvatar
            size={56}
            state={dictation.phase === "idle" ? avatarState : "working"}
          />
          <div>
            <strong>Seu agente pessoal, aqui dentro.</strong>
            <small>
              {m.preview
                ? "Demonstração · conecte o relay para ativar"
                : panel?.configured
                  ? freshness(panel) || panel.status
                  : "Aguardando conexão com o relay"}
            </small>
          </div>
        </div>
        {m.preview ? (
          <p>
            Na demonstração o Emerson não é conectado. No aplicativo, ele
            publica aqui as prioridades explicadas da sua vida pessoal e
            profissional.
          </p>
        ) : (
          <BriefingBody panel={panel} limit={3} />
        )}
        {pending.slice(0, 3).map((item) => (
          <SuggestionCard
            key={item.id}
            item={item}
            working={working}
            onAccept={() =>
              void action(
                () => api(`/emerson/suggestions/${item.id}/accept`, "POST"),
                "Sugestão aceita e colocada na sua agenda.",
              ).then((ok) => ok && celebrate())
            }
            onDismiss={() =>
              void action(
                () => api(`/emerson/suggestions/${item.id}/dismiss`, "POST"),
                "Sugestão recusada.",
              )
            }
          />
        ))}
        {latestAnswer && (
          <div className="emerson-answer">
            <EmersonAvatar size={32} state="idle" />
            <div>
              <small>Você perguntou: {latestAnswer.text}</small>
              <p>{latestAnswer.answer}</p>
              <ListenButton text={latestAnswer.answer ?? ""} />
            </div>
          </div>
        )}
        {!m.preview && (
          <form
            className="inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                await api("/emerson/questions", "POST", { text });
                setText("");
              }, "Pergunta enviada ao Emerson.");
            }}
          >
            <input
              aria-label="Perguntar ao Emerson"
              maxLength={4000}
              placeholder="Perguntar ao Emerson…"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <button
              type="button"
              aria-label={
                dictation.phase === "recording"
                  ? "Parar gravação"
                  : "Perguntar por áudio"
              }
              disabled={working || dictation.phase === "transcribing"}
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
                ? `${dictation.seconds}s`
                : dictation.phase === "transcribing"
                  ? "Transcrevendo…"
                  : "Áudio"}
            </button>
            <button
              className="primary"
              disabled={working || !panel?.configured || !text.trim()}
            >
              <Send size={16} aria-hidden /> Enviar
            </button>
          </form>
        )}
      </div>
    </Panel>
  );
}

export function Emerson({ m }: { m: Monitor }) {
  const { panel, working, action, avatarState, celebrate } = useEmerson(m);
  const [text, setText] = useState("");
  const dictation = useDictation(
    (spoken) =>
      setText((old) =>
        `${old.trim() ? `${old.trim()} ` : ""}${spoken}`.slice(0, 4000),
      ),
    (message) => m.fail(new Error(message)),
  );
  if (m.preview)
    return (
      <Panel title="Emerson">
        <div className="panel-body">
          <div className="emerson-head">
            <EmersonAvatar size={56} state="waking" />
            <div>
              <strong>Emerson</strong>
              <small>Demonstração</small>
            </div>
          </div>
          <p>
            Na demonstração o Emerson não é conectado. No aplicativo, ele
            publica aqui o briefing, as prioridades e as sugestões da sua agenda
            pessoal e profissional.
          </p>
        </div>
      </Panel>
    );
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
            <EmersonAvatar
              size={56}
              state={dictation.phase === "idle" ? avatarState : "working"}
            />
            <div>
              <strong>
                Prioridades explicadas, vida pessoal e profissional.
              </strong>
              <small>{freshness(panel) || panel?.status || ""}</small>
            </div>
          </div>
          <BriefingBody panel={panel} />
          <div className="toolbar">
            <label className="emerson-cadence">
              Atualizar prioridades a cada
              <select
                value={panel?.cadence_hours ?? 2}
                disabled={working}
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
              disabled={working || !panel?.configured}
              onClick={() =>
                void action(
                  () => api("/emerson/sync", "POST"),
                  "Emerson sincronizado.",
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
        title="Sugestões para sua agenda"
        action={<CalendarPlus size={18} aria-hidden />}
      >
        <div className="panel-body">
          {!panel?.suggestions.length && (
            <Empty
              icon={CalendarPlus}
              text="Nenhuma sugestão do Emerson ainda. Aceitar coloca o compromisso na sua agenda; recusar arquiva."
            />
          )}
          {panel?.suggestions.map((item) => (
            <SuggestionCard
              key={item.id}
              item={item}
              working={working}
              onAccept={() =>
                void action(
                  () => api(`/emerson/suggestions/${item.id}/accept`, "POST"),
                  "Sugestão aceita e colocada na sua agenda.",
                ).then((ok) => ok && celebrate())
              }
              onDismiss={() =>
                void action(
                  () => api(`/emerson/suggestions/${item.id}/dismiss`, "POST"),
                  "Sugestão recusada.",
                )
              }
            />
          ))}
        </div>
      </Panel>
      <Panel title="E-mails reanalisados pelo Emerson">
        <div className="panel-body">
          <p>
            A triagem local sinaliza os e-mails; o Emerson reanalisa a
            importância para sua vida pessoal e profissional a partir do resumo,
            sem receber o corpo completo.
          </p>
          {!panel?.email_reviews.length && (
            <Empty
              icon={MessageSquare}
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
      <Panel title="Perguntar ao Emerson">
        <form
          className="panel-body"
          onSubmit={(e) => {
            e.preventDefault();
            void action(async () => {
              await api("/emerson/questions", "POST", { text });
              setText("");
            }, "Pergunta enviada ao Emerson.");
          }}
        >
          <p>
            A conversa é assíncrona: a pergunta vai pelo relay e a resposta
            chega em minutos, não em segundos — o Emerson responde na vigia
            periódica dele na nuvem e o Monitor avisa quando a resposta chegar.
            Você pode perguntar por áudio: a gravação é transcrita aqui no
            computador, você revisa o texto e só o texto é enviado. Para
            respostas imediatas sobre os dados locais, use o Assistente.
          </p>
          <label>
            Sua pergunta
            <textarea
              required
              maxLength={4000}
              rows={3}
              placeholder="Ex.: o que eu priorizo amanhã de manhã?"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </label>
          <div className="toolbar">
            <button
              type="button"
              disabled={working || dictation.phase === "transcribing"}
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
                  : "Perguntar por áudio"}
            </button>
            <button
              className="primary"
              disabled={working || !panel?.configured || !text.trim()}
            >
              <Send size={16} aria-hidden /> Enviar pergunta
            </button>
          </div>
        </form>
        {panel && panel.questions.length > 0 && (
          <div className="panel-body">
            {panel.questions.map((question) => (
              <article className="emerson-question" key={question.id}>
                <div className="split">
                  <strong>
                    <MessageSquare size={16} aria-hidden /> {question.text}
                  </strong>
                  <span
                    className={`badge${question.status === "respondida" ? " success" : ""}`}
                  >
                    {statusLabel[question.status] ?? question.status}
                  </span>
                </div>
                <small>{when(question.created_at)}</small>
                {question.answer && (
                  <div className="emerson-answer">
                    <EmersonAvatar size={32} animated={false} />
                    <div>
                      <p>{question.answer}</p>
                      <ListenButton text={question.answer} />
                    </div>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </Panel>
    </>
  );
}
