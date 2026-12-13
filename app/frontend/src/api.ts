import { invoke, isTauri } from "@tauri-apps/api/core";

export type Demand = {
  id: number;
  title: string;
  front_id: number;
  contact: string;
  channel: string;
  stage: string;
  priority: string;
  due: string | null;
  next_action: string;
  return_date: string | null;
  summary: string;
  origin_ref?: string;
  /** manual | email | emerson | formulario | instagram | whatsapp | crm */
  origin_kind?: string;
  created_by?: string;
  feedback?: string;
};
export type DemandAttachment = {
  id: number;
  demand_id: number;
  original_name: string;
  organized_path: string;
  file_name: string;
  kind: string;
  person: string;
  doc_date: string | null;
  number: string;
  requested_by: string;
  personal: boolean;
  size: number;
  created_at: string;
};
export async function downloadAttachment(
  demandId: number,
  attachment: DemandAttachment,
) {
  const response = await request(
    `/demands/${demandId}/attachments/${attachment.id}/download`,
    "GET",
  );
  if (!response.ok) throw new Error("Não foi possível abrir o anexo.");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = attachment.file_name;
  link.target = "_blank";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
export type Importance = "acao" | "importante" | "revisar" | "info";
export type Analysis = {
  categoria: string;
  importancia: Importance;
  motivo: string;
  resumo: string;
  acao_sugerida: string | null;
  prazo_texto: string | null;
  prazo_iso: string | null;
  trecho_prazo: string | null;
  confianca: number;
  modelo: string;
  correcao: string | null;
  provisional: boolean;
};
export type Email = {
  id: number;
  account_id: number;
  account: string;
  front_id: number;
  sender: string;
  subject: string;
  date: string | null;
  body: string;
  has_attachments: boolean;
  analysis_status: string;
  analysis: Analysis | null;
  demand_id: number | null;
  suggestion_id: number | null;
  monitor_read?: boolean;
  triage_status?: string;
  imap_seen?: boolean;
};
export type Suggestion = {
  id: number;
  email_id: number;
  front_id: number;
  title: string;
  contact: string;
  summary: string;
  due: string | null;
};
export type Account = {
  id: number;
  front_id: number;
  address: string;
  host: string;
  port: number;
  username: string;
  status: string;
  status_detail: string;
  last_sync: string | null;
};
export type AccountInput = {
  front_id: number;
  address: string;
  host: string;
  port: number;
  username: string;
  password: string;
};
export type WritingStyle = {
  account_id: number;
  address: string;
  front_id: number;
  sent: number;
  profile: string;
  greeting: string;
  closing: string;
  words: number;
  edited: boolean;
  updated_at: string | null;
  sent_status: string;
};
export type Storage = {
  files_dir: string | null;
  source: string | null;
  ready: boolean;
  in_onedrive: boolean;
  last_backup: string | null;
  suggestion: string;
};
export type Ollama = { available: boolean; models: string[] };
export type EmersonPriority = {
  title: string;
  detail: string;
  area: string;
  urgency: string;
};
export type EmersonBriefing = {
  id: number;
  briefing_id: string;
  title: string;
  summary: string;
  priorities: EmersonPriority[];
  published_at: string;
  synced_at: string;
};
export type EmersonQuestionStatus =
  | "na_fila_local"
  | "aguardando_envio"
  | "aguardando_resposta"
  | "respondida";
export type EmersonAnswerActionType =
  | "add_event"
  | "update_event"
  | "create_demand"
  | "create_task";
/** Botão que a resposta do Emerson oferece; aplicar executa no Monitor. */
export type EmersonAnswerAction = {
  id: string | number;
  type: EmersonAnswerActionType | string;
  label: string;
  title?: string | null;
  starts_at?: string | null;
  ends_at?: string | null;
  front_id?: number | null;
  event_ref?: string | null;
  applied?: boolean;
  result?: string | Record<string, unknown> | null;
};
export type EmersonQuestion = {
  id: number;
  question_id: string;
  text: string;
  answer: string | null;
  status: EmersonQuestionStatus | string;
  created_at: string;
  answered_at: string | null;
  answer_actions?: EmersonAnswerAction[];
};
export type EmersonSuggestionKind =
  | "compromisso"
  | "demanda"
  | "tarefa"
  | "email"
  | "feedback"
  | "ambos";
/** Rascunho devolvido ao aceitar kind=email; nunca é enviado sozinho. */
export type EmailDraft = {
  to: string;
  subject: string;
  body: string;
  mailto: string;
};
export type EmersonSuggestion = {
  id: number;
  suggestion_id: string;
  title: string;
  detail: string;
  area: string;
  kind: EmersonSuggestionKind | string;
  front_id: number | null;
  starts_at: string | null;
  ends_at: string | null;
  email_to?: string | null;
  email_subject?: string | null;
  email_body?: string | null;
  context?: string | null;
  status: string;
  result?: string | Record<string, unknown> | null;
  draft?: EmailDraft | null;
  reminder_id: number | null;
  demand_id: number | null;
  created_at: string;
};
/** Ajustes que o usuário pode fazer no card antes de aceitar. */
export type EmersonSuggestionEdits = {
  title?: string;
  starts_at?: string;
  ends_at?: string;
  front_id?: number;
};
export type EmersonEmailReview = {
  id: number;
  email_id: number;
  subject: string;
  sender: string;
  qwen_importance: string | null;
  importance: string | null;
  explanation: string;
  area: string;
  reviewed_at: string | null;
};
export type EmersonPanel = {
  configured: boolean;
  status: string;
  last_sync: string;
  cadence_hours: number;
  next_expected_at: string | null;
  briefing: EmersonBriefing | null;
  questions: EmersonQuestion[];
  suggestions: EmersonSuggestion[];
  email_reviews: EmersonEmailReview[];
  config?: { cadence_hours?: number } | null;
};

/* ── Agenda editável ─────────────────────────────────────────────── */
/** Frentes pessoais têm id >= 101; as de trabalho são 1–4. */
export type PersonalFront = { id: number; name: string; color: string };
export type AgendaView = "mes" | "semana" | "dia" | "lista";
export type AgendaSettings = {
  view: AgendaView | string;
  show_weekend: boolean;
  /** Hora cheia (7) ou "07:00", conforme o backend devolver. */
  day_start: number | string;
  day_end: number | string;
  default_duration: number;
  default_front: number | null;
  hidden_fronts: number[];
  personal_fronts: PersonalFront[];
};
export type AgendaEvent = {
  ref: string;
  source: "event" | "reminder" | "demand" | "google" | string;
  /** Compromisso lido do Google Agenda: aparece, mas edita só no Google. */
  read_only?: boolean;
  google_id?: string;
  calendar_id?: string;
  calendar_name?: string;
  calendar_primary?: boolean;
  html_link?: string;
  id: number;
  title: string;
  starts_at: string;
  ends_at: string | null;
  all_day: boolean;
  front_id: number | null;
  location?: string | null;
  description?: string | null;
  status: string;
  demand_id?: number | null;
  reminder_minutes?: number | null;
};
export type AgendaGoogleState = {
  connected: boolean;
  email: string;
  error: string;
  read_only: boolean;
  count: number;
  configured?: boolean;
  /** nao_conectado | erro | vazio | ok — o motivo quando está zerado. */
  diagnosis?: string;
  window_start?: string | null;
  window_end?: string | null;
  last_sync?: string | null;
  calendars?: AgendaCalendarInfo[];
  calendars_error?: string;
};
export type AgendaCalendarInfo = {
  id?: string;
  name: string;
  primary: boolean;
  count: number;
  error?: string;
};
export type AgendaResponse = {
  events: AgendaEvent[];
  settings: AgendaSettings;
  google?: AgendaGoogleState;
};
export type AgendaEventInput = {
  title: string;
  starts_at: string;
  ends_at: string | null;
  all_day: boolean;
  front_id: number | null;
  location: string;
  description: string;
  reminder_minutes: number | null;
};
/** Convite pronto para o usuário enviar; o Monitor nunca envia sozinho. */
export type AgendaInvite = {
  subject: string;
  body: string;
  ics: string;
  mailto: string;
};
export type AppSettings = {
  model: string;
  priority_senders: string[];
  keep_model_warm?: boolean;
  triage_auto?: boolean;
  triage_mark_imap?: boolean;
};

/* ── Triagem automática com aprendizado ── */
export type TriageRule = {
  id: number;
  kind: "suprimir" | "rebaixar" | "priorizar" | string;
  match_type: string;
  pattern: string;
  front_id: number | null;
  hits: number;
  created_at: string;
};
export type TriageLogEntry = {
  id: number;
  email_id: number;
  action: string;
  detail: string;
  demand_id: number | null;
  imap_marked: boolean;
  sender: string;
  subject: string;
  monitor_read: boolean;
  created_at: string;
};
export type DemandFeedbackVerdict =
  | "urgente"
  | "nao_urgente"
  | "nao_demanda"
  | "nao_replicar";
export type ModelRuntime = {
  state: string;
  detail: string;
  load_seconds?: number;
};

/* ── Central de notificações, projetos conectados, base de conhecimento ── */
export type MonitorNotification = {
  id: number;
  kind: string;
  title: string;
  body: string;
  severity: "critica" | "importante" | "info" | string;
  front_id: number | null;
  source_type: string;
  source_ref: string;
  action_page: string;
  demand_id: number | null;
  reminder_id: number | null;
  read: boolean;
  dismissed_at: string | null;
  desktop_status: string;
  created_at: string;
};
export type ConnectedService = {
  kind: string;
  label: string;
  name: string;
  status: "ok" | "erro" | "sem_verificacao" | "nao_conectado" | "pausado" | string;
  detail: string;
  last_sync: string | null;
  error: string;
  action: string;
  ref: number | null;
};
export type ConnectedProject = {
  front_id: number;
  project: string;
  status: string;
  services: ConnectedService[];
};
export type KnowledgeFile = {
  name: string;
  relative_path: string;
  type: string;
  size: number;
  modified_at: string;
  summary: string;
};
export type KnowledgeProject = {
  front_id: number;
  project: string;
  folder: string | null;
  exists: boolean;
  files: KnowledgeFile[];
  count: number;
  profile: string;
  generated_profile: string;
};
export type KnowledgeOverview = {
  root: string | null;
  exists: boolean;
  projects: KnowledgeProject[];
};

export const stages = {
  novo: "Novo",
  qualificacao: "Em qualificação",
  preparar_proposta: "Preparar proposta",
  proposta_enviada: "Proposta enviada",
  aguardando_retorno: "Aguardando retorno",
  acompanhar: "Acompanhar",
  concluida: "Concluída",
  ganho: "Ganho",
  perdido: "Perdido",
};
export const importanceLabels: Record<Importance, string> = {
  acao: "Precisa de ação",
  importante: "Importante",
  revisar: "Revisar",
  info: "Informativo",
};
export const categoryLabels: Record<string, string> = {
  orcamento: "Orçamento",
  cliente: "Cliente",
  financeiro: "Financeiro",
  fornecedor: "Fornecedor",
  publicidade: "Publicidade",
  informativo: "Informativo",
  outro: "Outro",
};

export type Connection = { port: number; token: string };
let connection: Connection | null = null;
export function setConnection(value: Connection) {
  connection = value;
}
export async function connect() {
  if (isTauri()) {
    connection = await invoke<Connection>("connection");
    for (let attempt = 0; attempt < 30; attempt++) {
      try {
        await api("/health");
        return;
      } catch {
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
    }
    throw new Error("O backend está iniciando. Tente conectar novamente.");
  }
  throw new Error(
    "Abra o aplicativo desktop. A prévia de navegador não se conecta ao banco real.",
  );
}
function request(path: string, method: string, body?: unknown) {
  if (!connection) throw new Error("Backend indisponível.");
  return fetch(`http://127.0.0.1:${connection.port}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${connection.token}`,
      "Content-Type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
/** Envia a gravação ao backend, que transcreve com o modelo local. */
export async function transcribe(audio: Blob): Promise<string> {
  if (!connection) throw new Error("Backend indisponível.");
  const response = await fetch(
    `http://127.0.0.1:${connection.port}/assistant/transcribe`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${connection.token}`,
        "Content-Type": audio.type || "audio/webm",
      },
      body: audio,
    },
  );
  const body = await response.json().catch(() => null);
  if (!response.ok)
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : "Não foi possível transcrever o áudio.",
    );
  return String(body?.text ?? "");
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await request(path, method, body);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(
      typeof error?.detail === "string"
        ? error.detail
        : "Verifique os campos preenchidos e tente novamente.",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
/* ── Ponte Emerson e agenda: chamadas do contrato ────────────────── */
/** Perguntar nunca é bloqueado: sem ponte, a pergunta fica na fila local. */
export const emersonAsk = (text: string, context?: string) =>
  api<EmersonQuestion>("/emerson/questions", "POST", {
    text,
    ...(context ? { context } : {}),
  });
export const applyAnswerAction = (
  questionId: number | string,
  actionId: string | number,
) =>
  api<{ result?: string | Record<string, unknown>; applied?: boolean }>(
    `/emerson/questions/${questionId}/actions/${actionId}/apply`,
    "POST",
  );
export const acceptEmersonSuggestion = (
  id: number,
  edits?: EmersonSuggestionEdits,
) =>
  api<{
    result?: string | Record<string, unknown>;
    draft?: EmailDraft;
    to?: string;
    subject?: string;
    body?: string;
    mailto?: string;
  }>(`/emerson/suggestions/${id}/accept`, "POST", edits ?? {});
export const dismissEmersonSuggestion = (id: number) =>
  api(`/emerson/suggestions/${id}/dismiss`, "POST");
export const emersonSuggestionFeedback = (id: number, text: string) =>
  api(`/emerson/suggestions/${id}/feedback`, "POST", { text });

export const agendaEvents = (start: string, end: string) =>
  api<AgendaResponse>(
    `/agenda/events?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`,
  );
export const createAgendaEvent = (input: AgendaEventInput) =>
  api<AgendaEvent>("/agenda/events", "POST", input);
export const updateAgendaEvent = (
  ref: string,
  input: Partial<AgendaEventInput>,
) => api<AgendaEvent>(`/agenda/events/${encodeURIComponent(ref)}`, "PUT", input);
export const deleteAgendaEvent = (ref: string) =>
  api(`/agenda/events/${encodeURIComponent(ref)}`, "DELETE");
export const duplicateAgendaEvent = (ref: string) =>
  api<AgendaEvent>(`/agenda/events/${encodeURIComponent(ref)}/duplicate`, "POST");
export const completeAgendaEvent = (ref: string) =>
  api(`/agenda/events/${encodeURIComponent(ref)}/complete`, "POST");
export const agendaInvite = (ref: string) =>
  api<AgendaInvite>(`/agenda/events/${encodeURIComponent(ref)}/invite`);
export const saveAgendaSettings = (settings: AgendaSettings) =>
  api<AgendaSettings>("/agenda/ui-settings", "PUT", settings);

export type Preferences = {
  name: string;
  tagline: string;
  avatar: string;
  fronts: string[];
  front_icons: string[];
  primary: string;
  accent: string;
};
export type SocialProfile = {
  id: number;
  front_id: number;
  network: string;
  username: string;
  name: string;
  avatar: string;
  status: string;
  status_detail: string;
  last_sync: string | null;
  followers: number | null;
  posts: number | null;
  followers_change: number | null;
  change_days: number;
  posts_week: number | null;
  stories_week: number | null;
  likes_week: number | null;
  comments_week: number | null;
  method?: "api" | "browser";
  enabled?: boolean;
  auto_demands?: boolean;
  browser_path?: string;
  comments_detail?: string;
};
export type BrowserProfile = {
  account_id: number;
  name: string;
  username: string;
  path: string;
};
export type SocialComment = {
  id: number;
  profile_id: number;
  front_id: number;
  author: string;
  text: string;
  post_url: string;
  published_at: string;
  status: string;
  reason: string;
  demand_id: number | null;
};
export type Calendar = {
  client_id: string;
  configured: boolean;
  connected: boolean;
  email: string;
  last_sync: string | null;
  error: string;
  events: number;
  /** Leitura de volta: compromissos da conta exibidos no Monitor. */
  read_events?: number;
  read_last_sync?: string | null;
  read_error?: string;
  read_calendars?: { name: string; primary: boolean; count: number }[];
};
export type Attachment = {
  id: number;
  name: string;
  kind: string;
  size: number;
  chars: number;
  pages: number;
  truncated: boolean;
};
export type VoiceStatus = {
  size: string;
  sizes: { id: string; label: string; mb: number }[];
  engine: boolean;
  ready: boolean;
  downloading: boolean;
  progress: number;
  error: string;
};
export type Conversation = {
  id: number;
  mode: "work" | "general";
  title: string;
  updated_at: string;
};
export type AssistantRule = { id: number; text: string; source: string };
export type InferenceMetrics = {
  output_tokens?: number;
  input_tokens?: number;
  tokens_per_second?: number;
  generation_seconds?: number;
  prompt_seconds?: number;
  load_seconds?: number;
  total_seconds?: number;
  first_token_seconds?: number | null;
  wall_seconds?: number;
  model_calls?: number;
  attempts?: number;
};
export type AssistantRecord = {
  id: number;
  conversation_id: number | null;
  kind: string;
  status: string;
  model: string;
  detail: string;
  metrics: InferenceMetrics;
  skills: string[];
  created_at: string;
  finished_at: string | null;
};
export type AssistantSkill = {
  id: string;
  name: string;
  description: string;
  keywords: string;
  instructions: string;
  enabled: boolean;
  builtin: boolean;
  source_markdown?: string;
  source_name?: string;
};
export type AssistantDiagnostics = {
  model: string;
  context: number;
  keep_alive: string;
  available: boolean;
  record_limit: number;
  skills_per_request: number;
  loaded: {
    name: string;
    size: number;
    size_vram: number;
    context_length: number;
    expires_at: string;
  }[];
};
export type DraftBundle = {
  kind: "sequence" | "alternatives";
  items: { label: string; text: string }[];
  method?: "guided";
};
export type ChatAction = {
  kind: "reminder" | "demand";
  id: number;
  operation: string;
  text: string;
  when?: string;
  timezone?: string;
};
/** Envia uma pergunta a uma conversa salva e acompanha a resposta em partes. */
export async function conversationStream(
  id: number,
  content: string,
  on: {
    delta: (text: string) => void;
    rule: (rule: AssistantRule) => void;
    done: (conversation?: Conversation) => void;
    action?: (result: ChatAction) => void;
    metrics?: (result: InferenceMetrics) => void;
    drafts?: (result: DraftBundle) => void;
    status?: (text: string) => void;
    front_id?: number;
    attachments?: number[];
    task?: "next_messages";
  },
) {
  const response = await request(
    `/assistant/conversations/${id}/messages`,
    "POST",
    {
      content,
      ...(on.front_id ? { front_id: on.front_id } : {}),
      ...(on.attachments?.length ? { attachments: on.attachments } : {}),
      ...(on.task ? { task: on.task } : {}),
    },
  );
  if (!response.ok || !response.body)
    throw new Error("Não foi possível enviar a pergunta.");
  const reader = response.body.getReader(),
    decoder = new TextDecoder();
  let buffer = "",
    finished = false;
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";
    for (const line of lines) {
      if (!line.trim()) continue;
      const item = JSON.parse(line);
      if (item.error) throw new Error(item.error);
      if (item.delta) on.delta(item.delta);
      if (item.rule) on.rule(item.rule);
      if (item.action) on.action?.(item.action);
      if (item.metrics) on.metrics?.(item.metrics);
      if (item.drafts) on.drafts?.(item.drafts);
      if (item.status) on.status?.(item.status);
      if (item.done) {
        finished = true;
        on.done(item.conversation);
      }
    }
    if (done) break;
  }
  if (!finished)
    throw new Error(
      "A resposta foi interrompida. Reabra a conversa e tente novamente.",
    );
}
export async function pullModel(
  model: string,
  onProgress: (message: string) => void,
) {
  const response = await request("/ollama/pull", "POST", { model });
  if (!response.ok || !response.body)
    throw new Error("Não foi possível iniciar o download.");
  const reader = response.body.getReader(),
    decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";
    for (const line of lines) {
      if (!line.trim()) continue;
      const item = JSON.parse(line);
      if (item.error) throw new Error(item.error);
      onProgress(
        item.total
          ? `${item.status} · ${Math.round((item.completed / item.total) * 100)}%`
          : item.status,
      );
    }
    if (done) break;
  }
}
