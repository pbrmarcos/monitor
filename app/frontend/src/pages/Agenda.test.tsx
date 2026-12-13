import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Monitor } from "../store";
import { Agenda, AgendaDiagnosis, buildInvite, eventsOnDay, monthGrid, snap15, weekSummary } from "./Agenda";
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

  it("grade semanal mostra eventos de frentes variadas e o dia todo", async () => {
    render(<Agenda m={monitor()} />);
    await userEvent.click(screen.getByRole("button", { name: "Semana" }));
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
    await userEvent.click(screen.getByRole("button", { name: "Semana" }));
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
    await userEvent.click(screen.getByRole("button", { name: "Semana" }));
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
    await userEvent.click(screen.getByRole("button", { name: "Semana" }));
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
    await userEvent.click(screen.getByRole("button", { name: "Semana" }));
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

describe("Home seca: mês compacto + próximos (0.14.0-alpha.3)", () => {
  it("mês compacto e hoje/próximos com selo do Google e exame", () => {
    render(<Agenda m={monitor()} variant="home" />);
    expect(screen.getByRole("grid", { name: "Calendário do mês" })).toBeTruthy();
    expect(screen.getByLabelText("Hoje e próximos compromissos")).toBeTruthy();
    expect(screen.getAllByText("Consulta marcada no Google")[0]).toBeTruthy();
    expect(screen.getAllByText("Google Agenda").length).toBeGreaterThan(0);
  });

  it("visão mensal completa: clicar no dia mostra os compromissos dele", async () => {
    render(<Agenda m={monitor()} />);
    expect(screen.getByRole("button", { name: "Mês" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    const grid = screen.getByRole("grid", { name: "Calendário do mês" });
    expect(within(grid).getAllByRole("button")).toHaveLength(42);
    const withExam = within(grid)
      .getAllByRole("button")
      .find((b) => /compromissos/.test(b.getAttribute("aria-label") ?? ""));
    expect(withExam).toBeTruthy();
    await userEvent.click(withExam!);
    expect(withExam).toHaveAttribute("aria-pressed", "true");
  });

  it("diagnóstico explica o zero: não conectado, erro e janela vazia", () => {
    const noop = () => {};
    const { rerender } = render(
      <AgendaDiagnosis
        google={{ connected: false, email: "", error: "", read_only: true, count: 0, diagnosis: "nao_conectado" }}
        eventCount={0}
        onConnect={noop}
        onRetry={noop}
      />,
    );
    expect(screen.getByText(/conta não está conectada/)).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /Conectar em Configurações/ }),
    ).toBeTruthy();
    rerender(
      <AgendaDiagnosis
        google={{ connected: true, email: "pbrmarcos@gmail.com", error: "Sem conexão.", read_only: true, count: 0, diagnosis: "erro" }}
        eventCount={0}
        onConnect={noop}
        onRetry={noop}
      />,
    );
    expect(screen.getByText(/Não consegui ler o Google Agenda/)).toBeTruthy();
    rerender(
      <AgendaDiagnosis
        google={{
          connected: true, email: "pbrmarcos@gmail.com", error: "",
          read_only: true, count: 0, diagnosis: "vazio",
          window_start: "2026-12-01T00:00:00Z",
          window_end: "2027-03-01T00:00:00Z",
          calendars: [
            { name: "Agenda principal", primary: true, count: 0 },
            { name: "Família", primary: false, count: 0 },
          ],
        }}
        eventCount={0}
        onConnect={noop}
        onRetry={noop}
      />,
    );
    expect(screen.getByText(/nenhum compromisso na agenda principal/)).toBeTruthy();
    expect(screen.getByText(/Família \(0\)/)).toBeTruthy();
    expect(screen.getByText(/outra conta/)).toBeTruthy();
  });

  it("compromisso do Google abre somente leitura, sem salvar/excluir", async () => {
    render(<Agenda m={monitor()} variant="home" />);
    await userEvent.click(
      within(screen.getByLabelText("Hoje e próximos compromissos")).getByText(
        "Consulta marcada no Google",
      ),
    );
    expect(
      await screen.findByText("Compromisso do Google Agenda"),
    ).toBeTruthy();
    expect(screen.getByText(/Somente leitura no Monitor/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Salvar/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Excluir/ })).toBeNull();
    expect(screen.queryByLabelText("Título")).toBeNull();
  });

  it("eventsOnDay, weekSummary e monthGrid contam certo", () => {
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
    const grid = monthGrid(today);
    expect(grid).toHaveLength(42);
    expect(grid[0].getDay()).toBe(1); // começa na segunda
  });
});
