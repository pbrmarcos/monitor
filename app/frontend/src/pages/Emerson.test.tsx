import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as client from "../api";
import type { EmersonPanel } from "../api";
import type { Monitor } from "../store";
import {
  deriveAvatarState,
  EmersonAvatar,
  EmersonHome,
  freshness,
  SuggestionCard,
} from "./Emerson";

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
    render(<EmersonHome m={monitor()} />);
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
