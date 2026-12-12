import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as client from "../api";
import type { EmersonPanel } from "../api";
import type { Monitor } from "../store";
import {
  BridgePanel,
  deriveAvatarState,
  EmersonAvatar,
  EmersonDecisions,
  EmersonHome,
  freshness,
  QuestionCard,
  SuggestionCard,
  useEmerson,
} from "./Emerson";

function HomeWithDecisions({ m }: { m: Monitor }) {
  const emerson = useEmerson(m);
  return (
    <>
      <EmersonHome m={m} emerson={emerson} />
      <EmersonDecisions m={m} emerson={emerson} />
    </>
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const panel = (): EmersonPanel => ({
  configured: true,
  status: "Conectado",
  last_sync: new Date().toISOString(),
  cadence_hours: 2,
  next_expected_at: new Date(Date.now() + 90 * 60000).toISOString(),
  briefing: {
    id: 1,
    briefing_id: "briefing-1",
    title: "Prioridades de agora",
    summary: "Foco na proposta.",
    priorities: [
      {
        title: "Enviar proposta",
        detail: "Cliente aguarda desde ontem.",
        area: "Nextlink",
        urgency: "alta",
      },
    ],
    published_at: new Date(Date.now() - 30 * 60000).toISOString(),
    synced_at: new Date().toISOString(),
  },
  questions: [
    {
      id: 1,
      question_id: "q1",
      text: "O que priorizo?",
      answer: "A proposta primeiro.",
      status: "respondida",
      created_at: new Date().toISOString(),
      answered_at: new Date().toISOString(),
    },
  ],
  suggestions: [
    {
      id: 7,
      suggestion_id: "s1",
      title: "Consulta de pré-natal",
      detail: "Levar carteirinha e exames.",
      area: "pessoal",
      kind: "compromisso",
      front_id: null,
      starts_at: new Date(Date.now() + 86400000).toISOString(),
      ends_at: null,
      status: "pendente",
      reminder_id: null,
      demand_id: null,
      created_at: new Date().toISOString(),
    },
  ],
  email_reviews: [],
});

const monitor = () =>
  ({
    connected: true,
    preview: false,
    fail: vi.fn(),
    setNotice: vi.fn(),
    setPage: vi.fn(),
    refreshDemands: vi.fn(async () => {}),
  }) as unknown as Monitor;

describe("Painel Emerson", () => {
  it("mostra avatar, briefing com frescor, sugestão e resposta", async () => {
    vi.spyOn(client, "api").mockResolvedValue(panel() as never);
    render(<HomeWithDecisions m={monitor()} />);
    expect(await screen.findByText("Prioridades de agora")).toBeTruthy();
    expect(screen.getAllByText(/Atualizado há 30 min/).length).toBeGreaterThan(
      0,
    );
    expect(
      screen.getAllByText(/próxima atualização em 1h30/).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText("Consulta de pré-natal")).toBeTruthy();
    expect(screen.getByText("A proposta primeiro.")).toBeTruthy();
    expect(screen.getAllByAltText("Emerson").length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Perguntar por áudio")).toBeTruthy();
  });

  it("aceitar e recusar chamam as ações do card", async () => {
    const onAccept = vi.fn();
    const onDismiss = vi.fn();
    render(
      <SuggestionCard
        item={panel().suggestions[0]}
        working={false}
        onAccept={onAccept}
        onDismiss={onDismiss}
      />,
    );
    await userEvent.click(screen.getByText("Aceitar"));
    await userEvent.click(screen.getByText("Recusar"));
    expect(onAccept).toHaveBeenCalledOnce();
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it("frescor avisa quando a atualização está atrasada", () => {
    const late = panel();
    late.next_expected_at = new Date(Date.now() - 60000).toISOString();
    expect(freshness(late)).toContain("atrasada");
  });
});

describe("Avatar animado do Emerson", () => {
  it("mapeia estados reais para expressões, com prioridade", () => {
    const base = {
      waking: false,
      transient: null,
      working: false,
      pendingQuestion: false,
    } as const;
    expect(deriveAvatarState(base)).toBe("idle");
    expect(deriveAvatarState({ ...base, waking: true })).toBe("waking");
    expect(deriveAvatarState({ ...base, pendingQuestion: true })).toBe(
      "working",
    );
    expect(deriveAvatarState({ ...base, working: true, waking: true })).toBe(
      "waking",
    );
    expect(
      deriveAvatarState({ ...base, transient: "making", working: true }),
    ).toBe("making");
    expect(
      deriveAvatarState({ ...base, transient: "milestone", waking: true }),
    ).toBe("milestone");
  });

  it("mostra o GIF do estado pedido", () => {
    render(<EmersonAvatar size={56} state="working" />);
    const img = screen.getByAltText("Emerson") as HTMLImageElement;
    expect(img.dataset.avatarState).toBe("working");
    expect(img.src.startsWith("data:image/gif;base64,")).toBe(true);
  });

  it("em tamanho pequeno pode ficar estático", () => {
    render(<EmersonAvatar size={32} state="idle" animated={false} />);
    const img = screen.getByAltText("Emerson") as HTMLImageElement;
    expect(img.dataset.avatarState).toBe("static");
    expect(img.src.startsWith("data:image/gif")).toBe(false);
  });

  it("prefers-reduced-motion mostra o SVG estático", () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn(() => ({
        matches: true,
        media: "(prefers-reduced-motion: reduce)",
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      })),
    );
    render(<EmersonAvatar size={56} state="milestone" />);
    const img = screen.getByAltText("Emerson") as HTMLImageElement;
    expect(img.dataset.avatarState).toBe("static");
    expect(img.src.startsWith("data:image/gif")).toBe(false);
    vi.unstubAllGlobals();
  });

  it("na home ele acorda ao abrir", async () => {
    vi.spyOn(client, "api").mockResolvedValue(panel() as never);
    render(<EmersonHome m={monitor()} />);
    await screen.findByText("Prioridades de agora");
    const states = screen
      .getAllByAltText("Emerson")
      .map((img) => (img as HTMLImageElement).dataset.avatarState);
    expect(states).toContain("waking");
  });
});

describe("Concierge: fila local, feedback, edição e ações", () => {
  it("enviar e áudio ficam habilitados sem ponte, e a pergunta entra na fila local", async () => {
    const offline = panel();
    offline.configured = false;
    offline.briefing = null;
    offline.suggestions = [];
    offline.questions = [
      {
        id: 3,
        question_id: "q3",
        text: "Pergunta guardada?",
        answer: null,
        status: "na_fila_local",
        created_at: new Date().toISOString(),
        answered_at: null,
        answer_actions: [],
      },
    ];
    vi.spyOn(client, "api").mockResolvedValue(offline as never);
    const ask = vi
      .spyOn(client, "emersonAsk")
      .mockResolvedValue({ ...offline.questions[0], id: 4 } as never);
    const m = monitor();
    render(<EmersonHome m={m} />);
    expect(
      await screen.findByText(/1 pergunta guardada neste PC/),
    ).toBeTruthy();
    const audio = screen.getByLabelText("Perguntar por áudio");
    expect(audio).not.toBeDisabled();
    const input = screen.getByLabelText("Perguntar ao Emerson");
    await userEvent.type(input, "O que priorizo amanhã?");
    const send = screen.getByRole("button", { name: /Enviar/ });
    expect(send).not.toBeDisabled();
    await userEvent.click(send);
    expect(ask).toHaveBeenCalledWith("O que priorizo amanhã?", undefined);
    expect(m.setNotice).toHaveBeenCalledWith(
      expect.stringContaining("guardada neste PC"),
    );
  });

  it("card de feedback responde com texto", async () => {
    const onFeedback = vi.fn(async () => true);
    render(
      <SuggestionCard
        item={{
          ...panel().suggestions[0],
          kind: "feedback",
          title: "Como foi a visita?",
          starts_at: null,
        }}
        working={false}
        onAccept={vi.fn()}
        onDismiss={vi.fn()}
        onFeedback={onFeedback}
      />,
    );
    expect(screen.getByText(/Feedback ·/)).toBeTruthy();
    await userEvent.type(
      screen.getByLabelText("Sua resposta rápida"),
      "Foi boa, pediu a proposta.",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /Enviar resposta/ }),
    );
    expect(onFeedback).toHaveBeenCalledWith("Foi boa, pediu a proposta.");
  });

  it("aceitar com edição manda título, data e frente ajustados", async () => {
    const onAccept = vi.fn(async () => ({ resultText: "Agendado." }));
    render(
      <SuggestionCard
        item={panel().suggestions[0]}
        working={false}
        onAccept={onAccept}
        onDismiss={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: /Editar/ }));
    const title = screen.getByLabelText("Título");
    await userEvent.clear(title);
    await userEvent.type(title, "Consulta remarcada");
    await userEvent.selectOptions(
      screen.getByLabelText("Frente da sugestão"),
      "102",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /Aceitar com ajustes/ }),
    );
    expect(onAccept).toHaveBeenCalledWith(
      expect.objectContaining({
        title: "Consulta remarcada",
        front_id: 102,
        starts_at: expect.any(String),
      }),
    );
  });

  it("card de e-mail aceito mostra abrir no e-mail e copiar rascunho", async () => {
    const item = {
      ...panel().suggestions[0],
      kind: "email",
      title: "Responder o cliente",
      email_to: "ana@cliente.example",
      email_subject: "Re: proposta",
      email_body: "Oi, Ana!",
    };
    const onAccept = vi.fn(async () => ({
      resultText: "Rascunho pronto para você revisar e enviar.",
      draft: {
        to: "ana@cliente.example",
        subject: "Re: proposta",
        body: "Oi, Ana!",
        mailto: "mailto:ana%40cliente.example?subject=Re%3A%20proposta",
      },
    }));
    const { rerender } = render(
      <SuggestionCard
        item={item}
        working={false}
        onAccept={onAccept}
        onDismiss={vi.fn()}
      />,
    );
    expect(screen.getByText(/Rascunho de e-mail ·/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Aceitar/ }));
    rerender(
      <SuggestionCard
        item={{ ...item, status: "aceita", result: "Rascunho pronto." }}
        working={false}
        onAccept={onAccept}
        onDismiss={vi.fn()}
      />,
    );
    const open = await screen.findByRole("link", { name: /Abrir no e-mail/ });
    expect(open.getAttribute("href")).toContain("mailto:");
    expect(
      screen.getByRole("button", { name: /Copiar rascunho/ }),
    ).toBeTruthy();
  });

  it("resposta com answer_actions vira botões que aplicam e mostram o resultado", async () => {
    const onApply = vi.fn(async () => "Aplicado: Agendar sexta às 10h");
    render(
      <QuestionCard
        question={{
          id: 9,
          question_id: "q9",
          text: "Vale remarcar?",
          answer: "Vale. Posso agendar sexta.",
          status: "respondida",
          created_at: new Date().toISOString(),
          answered_at: new Date().toISOString(),
          answer_actions: [
            {
              id: "a1",
              type: "add_event",
              label: "Agendar sexta às 10h",
              applied: false,
            },
            {
              id: "a2",
              type: "create_demand",
              label: "Criar demanda",
              applied: true,
              result: "Demanda criada no Kanban.",
            },
          ],
        }}
        working={false}
        onApply={onApply}
      />,
    );
    expect(screen.getByText("Demanda criada no Kanban.")).toBeTruthy();
    await userEvent.click(
      screen.getByRole("button", { name: /Agendar sexta/ }),
    );
    expect(onApply).toHaveBeenCalledWith(
      expect.objectContaining({ id: 9 }),
      expect.objectContaining({ id: "a1", type: "add_event" }),
    );
    expect(
      await screen.findByText("Aplicado: Agendar sexta às 10h"),
    ).toBeTruthy();
  });

  it("pergunta na fila local mostra o estado guardada neste PC", () => {
    render(
      <QuestionCard
        question={{
          id: 5,
          question_id: "q5",
          text: "E amanhã?",
          answer: null,
          status: "na_fila_local",
          created_at: new Date().toISOString(),
          answered_at: null,
        }}
        working={false}
        onApply={vi.fn(async () => null)}
      />,
    );
    expect(screen.getByText("Guardada neste PC")).toBeTruthy();
    expect(
      screen.getByText(/envia sozinha quando a ponte for ligada/),
    ).toBeTruthy();
  });

  it("painel da ponte explica sem jargão onde colar endereço e token", () => {
    const m = { ...monitor(), preview: true } as Monitor;
    render(<BridgePanel m={m} />);
    expect(screen.getByText("Ligar a ponte com o Emerson")).toBeTruthy();
    expect(screen.getByLabelText("Endereço do relay")).toBeTruthy();
    expect(screen.getByLabelText("Token do aplicativo")).toBeTruthy();
    expect(screen.getByText(/guardada|guardadas/)).toBeTruthy();
  });
});
