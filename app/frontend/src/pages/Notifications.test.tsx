import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Monitor } from "../store";
import { defaultPrefs } from "../store";
import { NotificationBell, useNotifications } from "./Notifications";
import { ProjectsPanel } from "./Overview";
import { Files } from "./Other";

afterEach(cleanup);

const fakeMonitor = () =>
  ({
    preview: true,
    connected: false,
    front: 0,
    query: "",
    setQuery: vi.fn(),
    setPage: vi.fn(),
    setDetail: vi.fn(),
    setNotice: vi.fn(),
    fail: vi.fn(),
    demands: [],
    accounts: [],
    inbox: [],
    suggested: [],
    social: [],
    open: [],
    dueToday: [],
    visible: [],
    prefs: defaultPrefs,
    storage: {
      files_dir: "OneDrive/Monitor",
      source: "configuracao",
      ready: true,
      in_onedrive: true,
      last_backup: null,
      suggestion: "",
    },
    refreshInbox: vi.fn(async () => {}),
  }) as unknown as Monitor;

describe("central de notificações e projetos", () => {
  it("sino mostra não lidas, abre a central e dispensa sem repetir", async () => {
    const m = fakeMonitor();
    function Bell() {
      return <NotificationBell m={m} center={useNotifications(m)} />;
    }
    const user = userEvent.setup();
    render(<Bell />);
    const bell = await screen.findByRole("button", {
      name: /Notificações, 2 não lidas/,
    });
    await user.click(bell);
    expect(screen.getByText("Decisão pendente do Emerson")).toBeInTheDocument();
    expect(screen.getByText("Compromisso em breve")).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: /Dispensar: Compromisso em breve/ }),
    );
    expect(screen.queryByText("Compromisso em breve")).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Marcar todas como lidas" }),
    );
    expect(
      screen.getByRole("button", { name: "Notificações" }),
    ).toBeInTheDocument();
  });

  it("projetos conectados no mesmo padrão, agenda conectada fica", () => {
    render(<ProjectsPanel m={fakeMonitor()} sites={[]} />);
    expect(screen.getByText("Seus projetos conectados")).toBeInTheDocument();
    expect(screen.getByLabelText("Projeto Rocha Comercial")).toBeInTheDocument();
    expect(screen.getByLabelText("Projeto Pessoal")).toBeInTheDocument();
    expect(screen.getByText(/pbrmarcos@gmail\.com/)).toBeInTheDocument();
    expect(
      screen.getByText(/conta do Google Agenda conectada fica como está/),
    ).toBeInTheDocument();
  });

  it("arquivos mostram a base por projeto e o perfil do Emerson", () => {
    render(<Files m={fakeMonitor()} />);
    expect(
      screen.getByText("Base de conhecimento por projeto"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Base de Rocha Comercial")).toBeInTheDocument();
    expect(screen.getByLabelText("Base de Pessoal")).toBeInTheDocument();
    expect(screen.getAllByText("perfil-do-projeto.md").length).toBeGreaterThan(0);
    expect(
      screen.getByLabelText("Perfil de Rocha Comercial"),
    ).toBeInTheDocument();
  });
});
