import type {
  AgendaEvent,
  ConnectedProject,
  KnowledgeOverview,
  MonitorNotification,
  AgendaSettings,
  Analysis,
  Demand,
  Email,
  EmersonPanel,
  PersonalFront,
  SocialProfile,
  Suggestion,
} from "./api";

export const today = () => new Date().toLocaleDateString("en-CA");
const hoursAgo = (hours: number) =>
  new Date(Date.now() - hours * 3600000).toISOString();

const profile = (
  id: number,
  username: string,
  name: string,
  followers: number,
  posts: number,
  week: [number, number, number, number, number],
): SocialProfile => ({
  id,
  front_id: id,
  network: "instagram",
  username,
  name,
  avatar: "",
  status: "ok",
  status_detail: "",
  last_sync: hoursAgo(1),
  followers,
  posts,
  followers_change: week[0],
  change_days: 7,
  posts_week: week[1],
  stories_week: week[2],
  likes_week: week[3],
  comments_week: week[4],
});
export const demoSocial: SocialProfile[] = [
  profile(1, "rocha.exemplo", "Rocha Comercial", 2480, 214, [124, 3, 9, 412, 37]),
  profile(2, "nextlink.exemplo", "Nextlink", 1820, 156, [68, 2, 5, 268, 19]),
  profile(3, "carteira.exemplo", "Carteira Pronta", 965, 88, [-4, 1, 0, 97, 6]),
  profile(4, "webq.exemplo", "WebQ", 3210, 302, [146, 4, 12, 655, 48]),
];

export const demoDemands: Demand[] = [
  {
    id: 1,
    title: "Preparar proposta para Ana",
    front_id: 1,
    channel: "email",
    stage: "preparar_proposta",
    priority: "alta",
    due: today(),
    next_action: "Revisar escopo e enviar pelo canal original",
    return_date: null,
    summary: "Pedido de orçamento fictício para explorar o painel.",
    origin_kind: "email", created_by: "triagem", contact: "Ana Souza <ana@cliente.example>",
  },
  {
    id: 2,
    title: "Revisar briefing do projeto",
    front_id: 2,
    contact: "Pedro · exemplo",
    channel: "email",
    stage: "qualificacao",
    priority: "normal",
    due: today(),
    next_action: "Conferir os materiais recebidos",
    return_date: null,
    summary: "Briefing ilustrativo.",
    origin_kind: "email", created_by: "triagem",
  },
  {
    id: 5,
    title: "Preparar: Ultrassom (exemplo)",
    front_id: 102,
    contact: "Agenda · saude",
    channel: "agenda",
    stage: "novo",
    priority: "normal",
    due: today(),
    next_action:
      "Separar carteirinha do plano (Unimed), documento com foto e exames anteriores.",
    return_date: null,
    summary:
      "Preparação para o compromisso de ultrassom. Levar exames anteriores e chegar 15 minutos antes.",
    origin_kind: "agenda", created_by: "agenda",
  },
  {
    id: 3,
    title: "Atualizar apresentação comercial",
    front_id: 3,
    contact: "",
    channel: "manual",
    stage: "novo",
    priority: "normal",
    due: null,
    next_action: "Selecionar os projetos recentes",
    return_date: null,
    summary: "",
  },
  {
    id: 4,
    title: "Retornar sobre proposta enviada",
    front_id: 4,
    contact: "Clara · exemplo",
    channel: "manual",
    stage: "acompanhar",
    priority: "normal",
    due: null,
    next_action: "Consultar o retorno do cliente",
    return_date: today(),
    summary: "Acompanhamento de demonstração.",
  },
];

const analysis = (values: Partial<Analysis>): Analysis => ({
  categoria: "outro",
  importancia: "revisar",
  motivo: "",
  resumo: "",
  acao_sugerida: null,
  prazo_texto: null,
  prazo_iso: null,
  trecho_prazo: null,
  confianca: 0.9,
  modelo: "demonstração",
  correcao: null,
  provisional: false,
  ...values,
});
const email = (
  id: number,
  front: number,
  sender: string,
  subject: string,
  body: string,
  result: Partial<Analysis>,
): Email => ({
  id,
  account_id: front,
  account: `contato@${["rochacomercial", "nextlink", "carteirapronta", "webq"][front - 1]}.example`,
  front_id: front,
  sender,
  subject,
  date: hoursAgo(id * 3),
  body,
  has_attachments: false,
  analysis_status: "analisado",
  analysis: analysis({ resumo: body, ...result }),
  demand_id: null,
  suggestion_id: id === 1 ? 1 : null,
});

export const demoEmails: Email[] = [
  email(
    1,
    1,
    "Ana Souza <ana@cliente.example>",
    "Orçamento para novo projeto",
    "Olá, Marcos! Gostaria de receber um orçamento para nosso novo projeto. Preciso da proposta até sexta.",
    {
      categoria: "orcamento",
      importancia: "acao",
      motivo: "Pedido de orçamento com prazo.",
      acao_sugerida: "Enviar proposta para Ana",
      prazo_texto: "sexta",
      trecho_prazo: "Preciso da proposta até sexta.",
    },
  ),
  email(
    2,
    2,
    "Pedro Lima <pedro@cliente.example>",
    "Briefing e referências",
    "Segue o briefing para revisão. Podemos alinhar os detalhes na próxima conversa?",
    {
      categoria: "cliente",
      importancia: "importante",
      motivo: "Cliente enviou material para revisão.",
      acao_sugerida: "Revisar o briefing",
    },
  ),
  email(
    3,
    3,
    "Boletim de design <newsletter@boletim.example>",
    "Referências da semana",
    "Uma seleção de novidades e referências para sua leitura.",
    {
      categoria: "publicidade",
      importancia: "info",
      motivo: "Boletim informativo.",
    },
  ),
  email(
    4,
    4,
    "Carla Dias <carla@fornecedor.example>",
    "Sobre a entrega do material",
    "Oi! Acho que conseguimos entregar na semana que vem, mas ainda preciso confirmar.",
    {
      categoria: "fornecedor",
      importancia: "revisar",
      motivo: "Data ambígua, confira o prazo.",
      prazo_texto: "semana que vem",
    },
  ),
];
export const demoSuggestions: Suggestion[] = [
  {
    id: 1,
    email_id: 1,
    front_id: 1,
    title: "Enviar proposta para Ana",
    contact: "Ana Souza <ana@cliente.example>",
    summary: "Pedido de orçamento para um novo projeto, com prazo até sexta.",
    due: null,
  },
];
export const files = [
  { name: "Proposta_Ana.pdf", front: 1, category: "Proposta", size: "248 KB" },
  {
    name: "Briefing_projeto.docx",
    front: 2,
    category: "Briefing",
    size: "1,2 MB",
  },
  {
    name: "Apresentação_comercial.pdf",
    front: 3,
    category: "Material",
    size: "4,8 MB",
  },
];

/* ── Demonstração da home nova: agenda, Emerson concierge ────────── */
export const demoPersonalFronts: PersonalFront[] = [
  { id: 101, name: "Família", color: "#0e7490" },
  { id: 102, name: "Saúde", color: "#15803d" },
  { id: 103, name: "Finanças", color: "#854d0e" },
  { id: 104, name: "Casa", color: "#6d28d9" },
];
export const demoAgendaSettings: AgendaSettings = {
  view: "mes",
  show_weekend: true,
  day_start: 7,
  day_end: 20,
  default_duration: 60,
  default_front: 1,
  hidden_fronts: [],
  personal_fronts: demoPersonalFronts,
};

const mondayOf = (base: Date) => {
  const date = new Date(base);
  date.setHours(0, 0, 0, 0);
  date.setDate(date.getDate() - ((date.getDay() + 6) % 7));
  return date;
};
const at = (monday: Date, day: number, hour: number, minute = 0) => {
  const date = new Date(monday);
  date.setDate(monday.getDate() + day);
  date.setHours(hour, minute, 0, 0);
  return date.toISOString();
};

/** Semana fictícia ancorada na semana atual, para a home renderizar cheia. */
export function demoAgendaEvents(): AgendaEvent[] {
  const monday = mondayOf(new Date());
  const nextStart = new Date(Date.now() + 2 * 3600000);
  nextStart.setMinutes(nextStart.getMinutes() < 30 ? 30 : 0, 0, 0);
  if (nextStart.getTime() <= Date.now())
    nextStart.setTime(nextStart.getTime() + 3600000);
  const rows: [number, number, number, number, string, number, string][] = [
    // dia(seg=0), início h, início min, duração min, título, frente, local
    [0, 8, 30, 30, "Revisar caixa de entrada e prioridades", 2, ""],
    [0, 9, 0, 60, "Ligação com cliente sobre a proposta", 1, "Telefone"],
    [0, 11, 0, 60, "Bloco de foco: página do cliente", 4, ""],
    [0, 14, 0, 90, "Reunião de alinhamento do projeto", 2, "Vídeo"],
    [0, 17, 30, 60, "Treino", 102, "Academia"],
    [1, 9, 0, 60, "Visita a cliente industrial", 1, "Cliente · exemplo"],
    [1, 10, 30, 45, "Revisar preços e montar cotação", 1, ""],
    [1, 13, 30, 60, "Almoço em família", 101, "Casa"],
    [1, 15, 0, 60, "Call de descoberta — novo lead", 3, "Vídeo"],
    [1, 19, 0, 60, "Organizar contas do mês", 103, ""],
    [2, 8, 0, 45, "Consulta de rotina", 102, "Clínica · exemplo"],
    [2, 10, 0, 120, "Produção: site institucional", 4, ""],
    [2, 14, 30, 60, "Apresentar proposta comercial", 2, "Vídeo"],
    [2, 16, 0, 45, "Follow-up de propostas abertas", 1, ""],
    [3, 9, 30, 60, "Reunião com fornecedor", 1, "Vídeo"],
    [3, 11, 0, 60, "Revisar textos do manual técnico", 2, ""],
    [3, 15, 0, 90, "Demonstração para prospect", 3, "Vídeo"],
    [3, 18, 30, 90, "Jantar com a família", 101, "Casa"],
    [4, 9, 0, 45, "Fechamento da semana: demandas e e-mails", 2, ""],
    [4, 10, 30, 60, "Enviar propostas pendentes", 1, ""],
    [4, 14, 0, 60, "Planejar a próxima semana", 4, ""],
    [4, 16, 30, 60, "Resolver pendências da casa", 104, ""],
    [5, 9, 0, 120, "Feira e mercado", 104, ""],
    [5, 16, 0, 120, "Tarde em família", 101, "Parque"],
  ];
  const events: AgendaEvent[] = rows.map(
    ([day, hour, minute, duration, title, front, location], index) => {
      const starts = at(monday, day, hour, minute);
      return {
        ref: `event:${index + 1}`,
        source: "event",
        id: index + 1,
        title,
        starts_at: starts,
        ends_at: new Date(
          Date.parse(starts) + duration * 60000,
        ).toISOString(),
        all_day: false,
        front_id: front,
        location,
        description: "",
        status: "pendente",
        demand_id: null,
        reminder_minutes: 15,
      };
    },
  );
  // Dia de hoje sempre cheio na demonstração (qualquer dia da semana),
  // incluindo compromissos lidos do Google Agenda (somente leitura).
  const todayDate = new Date();
  const todayAt = (hour: number, minute = 0) => {
    const date = new Date(todayDate);
    date.setHours(hour, minute, 0, 0);
    return date.toISOString();
  };
  const demoRow = (
    id: number,
    title: string,
    start: string,
    duration: number,
    front: number | null,
    location: string,
    source = "event",
  ): AgendaEvent => ({
    ref: source === "google" ? `google:demo-${id}` : `event:${id}`,
    source,
    id: source === "google" ? 0 : id,
    ...(source === "google"
      ? {
          read_only: true,
          google_id: `demo-${id}`,
          html_link: "",
          calendar_id: id === 86 ? "familia@example" : "primary",
          calendar_name: id === 86 ? "Família" : "Agenda principal",
          calendar_primary: id !== 86,
        }
      : {}),
    title,
    starts_at: start,
    ends_at: new Date(Date.parse(start) + duration * 60000).toISOString(),
    all_day: false,
    front_id: front,
    location,
    description: "",
    status: "pendente",
    demand_id: null,
    reminder_minutes: source === "google" ? null : 15,
  });
  events.push(
    demoRow(80, "Começar o dia: prioridades e caixa de entrada", todayAt(8), 30, 2, ""),
    demoRow(81, "Consulta marcada no Google", todayAt(10), 60, null, "Clínica · exemplo", "google"),
    demoRow(82, "Almoço e pausa", todayAt(12, 30), 60, 101, "Casa"),
    demoRow(83, "Reunião com cliente sobre a proposta", todayAt(14), 60, 1, "Vídeo"),
    demoRow(84, "Revisar compromissos de amanhã", todayAt(17, 30), 30, 101, ""),
    demoRow(85, "Compromisso de amanhã no Google", new Date(Date.parse(todayAt(9)) + 86400000).toISOString(), 45, null, "Vídeo", "google"),
    demoRow(86, "Ultrassom (exame) no Google", new Date(Date.parse(todayAt(17)) + 2 * 86400000).toISOString(), 60, null, "Ultramater · exemplo", "google"),
    demoRow(87, "Consulta de pré-natal no Google", new Date(Date.parse(todayAt(10)) + 4 * 86400000).toISOString(), 60, null, "Clínica · exemplo", "google"),
  );
  // Mês fictício com compromissos espalhados, para a grade mensal.
  for (const [offset, title, front] of [
    [-9, "Visita a cliente", 1], [-5, "Revisão de proposta", 2],
    [6, "Demonstração para prospect", 3], [9, "Fechamento do mês", 103],
    [13, "Treinamento da equipe", 4], [17, "Almoço em família", 101],
  ] as [number, string, number][]) {
    const start = new Date(Date.parse(todayAt(9)) + offset * 86400000);
    events.push(demoRow(100 + offset + 20, title, start.toISOString(), 60, front, ""));
  }
  events.push(
    {
      ref: "event:90",
      source: "event",
      id: 90,
      title: "Aniversário em família",
      starts_at: at(monday, 5, 0),
      ends_at: at(monday, 6, 0),
      all_day: true,
      front_id: 101,
      location: "",
      description: "Levar o presente.",
      status: "pendente",
      demand_id: null,
      reminder_minutes: null,
    },
    {
      ref: "event:91",
      source: "event",
      id: 91,
      title: "Próximo passo com o cliente",
      starts_at: nextStart.toISOString(),
      ends_at: new Date(nextStart.getTime() + 45 * 60000).toISOString(),
      all_day: false,
      front_id: 1,
      location: "Vídeo",
      description: "Confirmar escopo e prazo da proposta.",
      status: "pendente",
      demand_id: null,
      reminder_minutes: 15,
    },
  );
  return events;
}

/** Painel fictício: ponte desligada, pergunta na fila, cards de cada tipo. */
export function demoEmersonPanel(): EmersonPanel {
  const monday = mondayOf(new Date());
  return {
    configured: false,
    status: "Ponte ainda não ligada (demonstração)",
    last_sync: hoursAgo(3),
    cadence_hours: 2,
    next_expected_at: new Date(Date.now() + 55 * 60000).toISOString(),
    briefing: {
      id: 1,
      briefing_id: "demo-briefing",
      title: "Prioridades de agora",
      summary:
        "A proposta do cliente é o gargalo da semana; o resto cabe ao redor dela.",
      priorities: [
        {
          title: "Enviar a proposta que o cliente aguarda",
          detail:
            "O pedido chegou ontem com prazo para sexta. É o item que destrava a semana.",
          area: "Rocha Comercial",
          urgency: "alta",
        },
        {
          title: "Confirmar a consulta da semana",
          detail: "Levar carteirinha e os exames recentes.",
          area: "Pessoal",
          urgency: "normal",
        },
        {
          title: "Revisar as contas antes do vencimento",
          detail: "Duas contas vencem no início da próxima semana.",
          area: "Finanças",
          urgency: "normal",
        },
      ],
      published_at: hoursAgo(1),
      synced_at: hoursAgo(1),
    },
    questions: [
      {
        id: 2,
        question_id: "demo-q2",
        text: "O que eu priorizo amanhã de manhã?",
        answer: null,
        status: "na_fila_local",
        created_at: hoursAgo(0.2),
        answered_at: null,
        answer_actions: [],
      },
      {
        id: 1,
        question_id: "demo-q1",
        text: "Vale remarcar a reunião de quinta?",
        answer:
          "Vale: ela colide com a demonstração. Posso mover para sexta de manhã e criar uma demanda de preparação.",
        status: "respondida",
        created_at: hoursAgo(5),
        answered_at: hoursAgo(4),
        answer_actions: [
          {
            id: "demo-a1",
            type: "add_event",
            label: "Agendar sexta às 10h",
            title: "Reunião remarcada",
            starts_at: at(monday, 4, 10),
            ends_at: at(monday, 4, 11),
            front_id: 2,
            applied: false,
            result: null,
          },
          {
            id: "demo-a2",
            type: "create_demand",
            label: "Criar demanda de preparação",
            title: "Preparar material da reunião",
            front_id: 2,
            applied: false,
            result: null,
          },
        ],
      },
    ],
    suggestions: [
      {
        id: 11,
        suggestion_id: "demo-s1",
        title: "Ligar para o cliente sobre a proposta",
        detail:
          "Por quê: o e-mail de ontem pede retorno até sexta e ainda não virou demanda.",
        area: "profissional",
        kind: "demanda",
        front_id: 1,
        starts_at: null,
        ends_at: null,
        status: "pendente",
        result: null,
        reminder_id: null,
        demand_id: null,
        created_at: hoursAgo(1),
      },
      {
        id: 12,
        suggestion_id: "demo-s2",
        title: "Bloco de foco para fechar a proposta",
        detail:
          "Por quê: sua agenda tem um vão de 2h amanhã de manhã, antes da visita.",
        area: "profissional",
        kind: "compromisso",
        front_id: 1,
        starts_at: at(monday, 1, 8),
        ends_at: at(monday, 1, 10),
        status: "pendente",
        result: null,
        reminder_id: null,
        demand_id: null,
        created_at: hoursAgo(1),
      },
      {
        id: 13,
        suggestion_id: "demo-s3",
        title: "Responder o cliente sobre o prazo",
        detail:
          "Por quê: ele perguntou ontem e a resposta destrava a proposta. Rascunho pronto para você revisar.",
        area: "profissional",
        kind: "email",
        front_id: 1,
        starts_at: null,
        ends_at: null,
        email_to: "ana@cliente.example",
        email_subject: "Re: Orçamento para novo projeto",
        email_body:
          "Oi, Ana! Consigo te enviar a proposta até sexta de manhã. Qualquer ajuste de escopo, me fala por aqui. Obrigado!",
        status: "pendente",
        result: null,
        reminder_id: null,
        demand_id: null,
        created_at: hoursAgo(1),
      },
      {
        id: 14,
        suggestion_id: "demo-s4",
        title: "Como foi a visita ao cliente?",
        detail:
          "Você tinha uma visita hoje cedo. Me conta como foi que eu preparo o próximo passo.",
        area: "profissional",
        kind: "feedback",
        front_id: 1,
        starts_at: null,
        ends_at: null,
        status: "pendente",
        result: null,
        reminder_id: null,
        demand_id: null,
        created_at: hoursAgo(0.5),
      },
      {
        id: 15,
        suggestion_id: "demo-s5",
        title: "Separar os exames da consulta",
        detail: "Por quê: a consulta é esta semana e os exames estão no e-mail.",
        area: "pessoal",
        kind: "tarefa",
        front_id: 102,
        starts_at: at(monday, 2, 7, 30),
        ends_at: null,
        status: "pendente",
        result: null,
        reminder_id: null,
        demand_id: null,
        created_at: hoursAgo(2),
      },
    ],
    email_reviews: [
      {
        id: 1,
        email_id: 1,
        subject: "Orçamento para novo projeto",
        sender: "Ana Souza <ana@cliente.example>",
        qwen_importance: "importante",
        importance: "acao",
        explanation:
          "Pedido com prazo explícito e cliente aguardando: é a ação número um da semana.",
        area: "profissional",
        reviewed_at: hoursAgo(1),
      },
    ],
    config: { cadence_hours: 2 },
  };
}

const notice = (
  id: number,
  kind: string,
  title: string,
  body: string,
  severity: string,
  action_page: string,
): MonitorNotification => ({
  id, kind, title, body, severity, front_id: 1, source_type: kind,
  source_ref: String(id), action_page, demand_id: null, reminder_id: null,
  read: false, dismissed_at: null, desktop_status: "silenciada",
  created_at: hoursAgo(id),
});
export const demoNotifications: MonitorNotification[] = [
  notice(1, "decisao", "Decisão pendente do Emerson",
    "Criar demanda do orçamento da Ana", "importante", "Emerson"),
  notice(3, "compromisso", "Compromisso em breve",
    "Consulta marcada no Google", "importante", "Visão geral"),
];
const service = (
  kind: string, label: string, name: string, status: string,
  detail = "", action = "",
) => ({
  kind, label, name, status, detail, last_sync: hoursAgo(1), error: "",
  action, ref: null,
});
export const demoConnected: ConnectedProject[] = [1, 2, 3, 4].map((front) => ({
  front_id: front,
  project: ["Rocha Comercial", "Nextlink", "Carteira Pronta", "WebQ"][front - 1],
  status: "ok",
  services: [
    service("email", "E-mail",
      `contato@${["rochacomercial", "nextlink", "carteirapronta", "webq"][front - 1]}.example`,
      "ok", "Caixa somente leitura (IMAP)", "sync_email"),
    service("site", "Site", ["Rocha Comercial", "Nextlink", "Carteira Pronta", "WebQ"][front - 1],
      "ok", "Online", "check_site"),
    service("knowledge", "Base de conhecimento",
      `Base de conhecimento/${["Rocha Comercial", "Nextlink", "Carteira Pronta", "WebQ"][front - 1]}`,
      "ok", "3 arquivo(s) indexados", "open_files"),
  ],
})).concat([{
  front_id: 101, project: "Pessoal", status: "ok",
  services: [
    service("agenda", "Google Agenda", "pbrmarcos@gmail.com", "ok",
      "Compromissos lidos; a conta conectada fica como está", "sync_calendar"),
    service("knowledge", "Base de conhecimento", "Base de conhecimento/Pessoal",
      "ok", "2 arquivo(s) indexados", "open_files"),
  ],
}]);
export const demoKnowledge: KnowledgeOverview = {
  root: "OneDrive/Monitor/Base de conhecimento",
  exists: true,
  projects: [1, 2, 3, 4, 101].map((front) => {
    const project = front === 101 ? "Pessoal"
      : ["Rocha Comercial", "Nextlink", "Carteira Pronta", "WebQ"][front - 1];
    return {
      front_id: front, project, exists: true, count: 2,
      folder: `OneDrive/Monitor/Base de conhecimento/${project}`,
      profile: front === 1 ? "Rocha Comercial representa linhas industriais." : "",
      generated_profile: `${project}: 2 arquivo(s) na base.`,
      files: [
        { name: "perfil-do-projeto.md", relative_path: "perfil-do-projeto.md",
          type: "md", size: 2048, modified_at: hoursAgo(5),
          summary: `Contexto e prioridades de ${project}.` },
        { name: "tabela-de-precos.csv", relative_path: "tabela-de-precos.csv",
          type: "csv", size: 8192, modified_at: hoursAgo(30),
          summary: "Itens, códigos e condições comerciais." },
      ],
    };
  }),
};
