import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Monitor } from "../store";
import { defaultPrefs } from "../store";
import { demoDemands } from "../demo";
import { Overview } from "./Overview";
import { groupByDay } from "./Notifications";
import type { MonitorNotification } from "../api";

afterEach(cleanup);

const fakeMonitor = () =>
  ({
    preview: true,
    connected: false,
    front: 0,
    demands: demoDemands,
    visible: demoDemands,
    open: demoDemands,
    dueToday: [],
    inbox: [],
    suggested: [],
    accounts: [],
    social: [],
    prefs: defaultPrefs,
    setPage: vi.fn(),
    setDetail: vi.fn(),
    setNotice: vi.fn(),
    fail: vi.fn(),
    refreshDemands: vi.fn(async () => {}),
    refreshInbox: vi.fn(async () => {}),
  }) as unknown as Monitor;

describe("visão geral seca (0.14.0-alpha.3)", () => {
  it("quatro blocos: status, Emerson, agenda e demandas automáticas", () => {
    render(<Overview m={fakeMonitor()} />);
    expect(screen.getByLabelText("Status dos projetos")).toBeTruthy();
    expect(screen.getByText("Rocha Comercial")).toBeTruthy();
    expect(screen.getByText("Emerson")).toBeTruthy();
    expect(screen.getByText("Sua agenda")).toBeTruthy();
    expect(screen.getByText("Demandas automáticas")).toBeTruthy();
    // A antiga central de prioridades e a grade de projetos saíram da home.
    expect(screen.queryByText("Central de prioridades")).toBeNull();
    expect(screen.queryByText("Seus projetos conectados")).toBeNull();
  });

  it("feedback na demanda automática registra o veredito", async () => {
    render(<Overview m={fakeMonitor()} />);
    const buttons = screen.getAllByRole("button", {
      name: "Não replicar assim",
    });
    expect(buttons.length).toBeGreaterThan(0);
    await userEvent.click(buttons[0]);
    expect(buttons[0]).toHaveAttribute("aria-pressed", "true");
  });

  it("notificações agrupam por dia", () => {
    const base = {
      kind: "email",
      title: "x",
      body: "",
      severity: "info",
      front_id: null,
      source_type: "",
      source_ref: "",
      action_page: "",
      demand_id: null,
      reminder_id: null,
      read: false,
      dismissed_at: null,
      desktop_status: "",
    } as MonitorNotification;
    const groups = groupByDay([
      { ...base, id: 1, created_at: new Date().toISOString() },
      {
        ...base,
        id: 2,
        created_at: new Date(Date.now() - 86400000).toISOString(),
      },
      {
        ...base,
        id: 3,
        created_at: new Date(Date.now() - 5 * 86400000).toISOString(),
      },
    ]);
    expect(groups.map((g) => g.label).slice(0, 2)).toEqual(["Hoje", "Ontem"]);
    expect(groups).toHaveLength(3);
  });
});
