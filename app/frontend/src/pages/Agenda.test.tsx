import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Monitor } from "../store";
import { Agenda, buildInvite, eventsOnDay, snap15, weekSummary } from "./Agenda";
import { demoAgendaEvents } from "../demo";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const monitor = () =>
  ({
    connected: false,
    preview: true,
    front: 0,
    demands: [],
    visible: [],
    fail: vi.fn(),
    setNotice: vi.fn(),
    setPage: vi.fn(),
    setDetail: vi.fn(),
    refreshDemands: vi.fn(async () => {}),
  }) as unknown as Monitor;

describe("Agenda editável (demonstração)", () => {
  it("snap de 15 minutos", () => {
    expect(snap15(0)).toBe(0);
    expect(snap15(7)).toBe(0);
    expect(snap15(8)).toBe(15);
    expect(snap15(44)).toBe(45);
    expect(snap15(67)).toBe(60);
  });

  it("grade semanal mostra eventos de frentes variadas e o dia todo", () => {
    render(<Agenda m={monitor()} />);
    expect(screen.getByText("Sua agenda")).toBeTruthy();
    expect(
      screen.getByText("Ligação com cliente sobre a proposta"),
    ).toBeTruthy();
    expect(screen.getByText("Aniversário em família")).toBeTruthy();
    expect(screen.getAllByText("Hoje").length).toBeGreaterThan(0);
    // Legenda/filtro inclui frentes pessoais.
    expect(
      screen.getByRole("button", { name: /Ocultar Família na agenda/ }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /Ocultar Saúde na agenda/ }),
    ).toBeTruthy();
  });

  it("cria compromisso pelo botão Novo e ele aparece na grade", async () => {
    render(<Agenda m={monitor()} />);
    await userEvent.click(
      screen.getByRole("button", { name: /Novo compromisso/ }),
    );
    await userEvent.type(
      screen.getByLabelText("Título"),
      "Reunião de teste da agenda",
    );
    await userEvent.click(screen.getByRole("button", { name: /Agendar/ }));
    expect(
      await screen.findByText("Reunião de teste da agenda"),
    ).toBeTruthy();
  });

  it("clicar em horário vazio abre o modal de criação", async () => {
    render(<Agenda m={monitor()} />);
    const columns = screen.getAllByRole("button", {
      name: /Criar compromisso em/,
    });
    fireEvent.click(columns[0], { clientY: 84 });
    expect((await screen.findAllByText("Novo compromisso")).length).toBeGreaterThan(1);
    expect(screen.getByLabelText("Título")).toBeTruthy();
    expect(screen.getByLabelText("Frente do compromisso")).toBeTruthy();
  });

  it("clicar no evento edita; convite por e-mail abre mailto e copia", async () => {
    render(<Agenda m={monitor()} />);
    await userEvent.click(
      screen.getByText("Ligação com cliente sobre a proposta"),
    );
    expect(await screen.findByText("Editar compromisso")).toBeTruthy();
    const title = screen.getByLabelText("Título");
    await userEvent.clear(title);
    await userEvent.type(title, "Ligação remarcada com o cliente");
    await userEvent.click(
      screen.getByRole("button", { name: /Enviar por e-mail/ }),
    );
    const open = await screen.findByRole("link", {
      name: /Abrir no e-mail/,
    });
    expect(open.getAttribute("href")).toContain("mailto:");
    expect(screen.getByRole("button", { name: /Copiar texto/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Baixar .ics/ })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Salvar/ }));
    expect(
      await screen.findByText("Ligação remarcada com o cliente"),
    ).toBeTruthy();
  });

  it("ajustes: desligar fim de semana e renomear frente pessoal", async () => {
    render(<Agenda m={monitor()} />);
    await userEvent.click(screen.getByRole("button", { name: /Ajustes/ }));
    const weekend = screen.getByLabelText("Mostrar fim de semana");
    expect(weekend).toBeChecked();
    await userEvent.click(weekend);
    expect(
      screen.getAllByRole("button", { name: /Criar compromisso em/ }),
    ).toHaveLength(5);
    const name = screen.getByLabelText("Nome da frente pessoal 1");
    await userEvent.clear(name);
    await userEvent.type(name, "Família e casa");
    await userEvent.click(
      screen.getByRole("button", { name: /Salvar frentes pessoais/ }),
    );
    expect(
      screen.getByRole("button", {
        name: /Ocultar Família e casa na agenda/,
      }),
    ).toBeTruthy();
  });

  it("visão lista agrupa por dia e abre a edição", async () => {
    render(<Agenda m={monitor()} />);
    await userEvent.click(screen.getByRole("button", { name: "Lista" }));
    expect(screen.getAllByText("Hoje").length).toBeGreaterThan(0);
    const row = screen.getByText("Próximo passo com o cliente");
    await userEvent.click(row);
    expect(await screen.findByText("Editar compromisso")).toBeTruthy();
  });

  it("buildInvite gera assunto, corpo, mailto e .ics válidos", () => {
    const invite = buildInvite({
      title: "Reunião; teste",
      starts_at: new Date("2026-12-14T10:00:00").toISOString(),
      ends_at: new Date("2026-12-14T11:00:00").toISOString(),
      location: "Vídeo",
      description: "Pauta",
    });
    expect(invite.subject).toContain("Reunião; teste");
    expect(invite.body).toContain("Onde: Vídeo");
    expect(invite.mailto.startsWith("mailto:?subject=")).toBe(true);
    expect(invite.ics).toContain("BEGIN:VEVENT");
    expect(invite.ics).toContain("SUMMARY:Reunião\\; teste");
  });
});

describe("Home: dia completo + semana resumida (0.14.0-alpha.2)", () => {
  it("faixa da semana tem 7 dias com contagem e o dia de hoje vem completo", () => {
    render(<Agenda m={monitor()} variant="home" />);
    const strip = screen.getByRole("group", { name: "Semana resumida" });
    expect(within(strip).getAllByRole("button")).toHaveLength(7);
    // Dia completo de hoje: vários compromissos, não só o próximo.
    expect(screen.getByLabelText(/Dia completo:/)).toBeTruthy();
    expect(
      screen.getAllByText("Começar o dia: prioridades e caixa de entrada")[0],
    ).toBeTruthy();
    expect(screen.getAllByText("Almoço e pausa")[0]).toBeTruthy();
    expect(screen.getAllByText("Revisar compromissos de amanhã")[0]).toBeTruthy();
    // Selo do Google no compromisso lido da conta.
    expect(screen.getAllByText("Consulta marcada no Google")[0]).toBeTruthy();
    expect(screen.getAllByText("Google Agenda").length).toBeGreaterThan(0);
    expect(screen.getByText(/somente leitura no/)).toBeTruthy();
  });

  it("clicar num dia da faixa torna esse dia o destaque", async () => {
    render(<Agenda m={monitor()} variant="home" />);
    const strip = screen.getByRole("group", { name: "Semana resumida" });
    const target = within(strip)
      .getAllByRole("button")
      .find((button) => button.getAttribute("aria-pressed") !== "true")!;
    await userEvent.click(target);
    expect(target).toHaveAttribute("aria-pressed", "true");
    const timeline = screen.getByLabelText(/Dia completo:/);
    expect(
      within(timeline).queryByText(
        "Começar o dia: prioridades e caixa de entrada",
      ),
    ).toBeNull();
  });

  it("compromisso do Google abre somente leitura, sem salvar/excluir", async () => {
    render(<Agenda m={monitor()} variant="home" />);
    await userEvent.click(within(screen.getByLabelText(/Dia completo:/)).getByText("Consulta marcada no Google"));
    expect(
      await screen.findByText("Compromisso do Google Agenda"),
    ).toBeTruthy();
    expect(screen.getByText(/Somente leitura no Monitor/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Salvar/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Excluir/ })).toBeNull();
    expect(screen.queryByLabelText("Título")).toBeNull();
  });

  it("eventsOnDay e weekSummary contam o dia e a semana", () => {
    const events = demoAgendaEvents();
    const today = new Date();
    const rows = eventsOnDay(events, today);
    expect(rows.length).toBeGreaterThanOrEqual(5);
    expect(rows.some((e) => e.source === "google")).toBe(true);
    const monday = new Date(today);
    monday.setDate(today.getDate() - ((today.getDay() + 6) % 7));
    const summary = weekSummary(events, monday);
    expect(summary).toHaveLength(7);
    expect(summary.reduce((sum, d) => sum + d.count, 0)).toBeGreaterThan(10);
    for (const day of summary) expect(day.titles.length).toBeLessThanOrEqual(2);
  });
});
