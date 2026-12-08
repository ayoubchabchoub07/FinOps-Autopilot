import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "../src/App";

const provenance = {
  data_source: "synthetic",
  adapter: "synthetic",
  label: "SYNTHETIC/DEMO",
  currency: "USD",
  cost_basis: "unblended",
  curated_run_id: "abcdef0123456789",
  ml_run_id: "ml",
  model_version: "xgboost@test",
  forecast_generated_at: "2026-01-01T00:00:00Z",
};
const meta = {
  services: ["EC2", "S3"],
  accounts: ["acct-a", "acct-b"],
  first_date: "2025-11-01",
  last_observed_date: "2025-12-10",
  as_of: "2025-12-10",
};
const overview = {
  as_of: "2025-12-10",
  mtd: {
    cost_amount: "168",
    last_observed_date: "2025-12-10",
    missing_count: 1,
    last_ingested_at: null,
    actuals_complete: false,
  },
  forecast_eom: null,
  forecast_eom_incomplete_actuals: {
    forecast_eom: "525",
    budget_variance: "25",
  },
  forecast_reason: "actuals_incomplete_missing_observations",
  budget: "500",
  budget_variance: null,
  top_services: [
    { service_name: "EC2", cost_amount: "150" },
    { service_name: "S3", cost_amount: "18" },
  ],
  open_anomalies: 2,
  next_30_days_forecast: {
    total: "510",
    first_target: "2025-12-11",
    last_target: "2026-01-09",
  },
};

type Handler = (url: URL) => { status?: number; body: unknown };
let calls: string[] = [];

function serve(routes: Record<string, Handler>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = new URL(input, "http://localhost");
      calls.push(url.pathname + url.search);
      const handler = routes[url.pathname];
      if (!handler) throw new Error(`unexpected ${url.pathname}`);
      const { status = 200, body } = handler(url);
      void init;
      return { ok: status < 400, status, json: async () => body };
    }),
  );
}
const ok = (data: unknown) => ({ body: { data, meta: { provenance } } });

beforeEach(() => {
  window.location.hash = "";
});
afterEach(() => vi.unstubAllGlobals());

test("overview shows controlled KPIs, demo label and navigation", async () => {
  serve({ "/api/kpis/overview": () => ok(overview) });
  render(<App />);
  expect(await screen.findByText("Dépense du mois (MTD)")).toBeInTheDocument();
  expect(screen.getByText("LOCAL · SYNTHETIC/DEMO")).toBeInTheDocument();
  const navigation = screen.getByRole("navigation");
  for (const name of [
    "Vue d’ensemble",
    "Explorateur de coûts",
    "Prévisions et budgets",
    "Anomalies",
    "Ressources et optimisation",
    "Assistant",
  ])
    expect(within(navigation).getByRole("link", { name })).toBeInTheDocument();
  expect(
    screen.getByText(/1 observation\(s\) manquante\(s\)/),
  ).toBeInTheDocument();
  expect(screen.getByText(/Dépassement prévu/)).toBeInTheDocument();
  // End of month and next-30-days are two different figures, both displayed.
  expect(screen.getByText(/525,00/)).toBeInTheDocument();
  expect(screen.getByText(/510,00/)).toBeInTheDocument();
  expect(screen.getByText(/≠ fin de mois/)).toBeInTheDocument();
  expect(screen.getByText(/Source :/)).toHaveTextContent("SYNTHETIC/DEMO");
});

test("a protected API asks for a token and sends it as a bearer header", async () => {
  const seen: (string | undefined)[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_input: string, init?: RequestInit) => {
      const header = (init?.headers as Record<string, string> | undefined)
        ?.Authorization;
      seen.push(header);
      return header === "Bearer secret-token-0123456789abcdef"
        ? { ok: true, status: 200, json: async () => ok(overview).body }
        : {
            ok: false,
            status: 401,
            json: async () => ({ detail: { error: "unauthorized" } }),
          };
    }),
  );
  render(<App />);
  const form = await screen.findByRole("form", { name: "Connexion" });
  fireEvent.change(within(form).getByLabelText(/jeton/), {
    target: { value: " secret-token-0123456789abcdef " },
  });
  fireEvent.submit(form);
  expect(await screen.findByText("Dépense du mois (MTD)")).toBeInTheDocument();
  expect(screen.queryByRole("form", { name: "Connexion" })).toBeNull();
  expect(seen[0]).toBeUndefined();
  expect(seen.at(-1)).toBe("Bearer secret-token-0123456789abcdef");
  expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
});

test("pipeline error shows no figure and allows a retry", async () => {
  let attempt = 0;
  serve({
    "/api/kpis/overview": () =>
      attempt++ === 0
        ? {
            status: 503,
            body: {
              error: "data_unavailable",
              reason: "curated_snapshot_invalid",
            },
          }
        : ok(overview),
  });
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Les données du pipeline local sont indisponibles.",
  );
  expect(screen.queryByText(/168/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Réessayer" }));
  expect(await screen.findByText("Dépense du mois (MTD)")).toBeInTheDocument();
});

test("empty month displays an empty state instead of zero", async () => {
  serve({
    "/api/kpis/overview": () =>
      ok({
        ...overview,
        mtd: { ...overview.mtd, cost_amount: null, last_observed_date: null },
        top_services: [],
      }),
  });
  render(<App />);
  expect(
    await screen.findByText(/Aucun coût observé sur ce mois/),
  ).toBeInTheDocument();
  expect(screen.queryByText("Dépense du mois (MTD)")).not.toBeInTheDocument();
});

test("cost explorer filters change the request and the displayed total", async () => {
  window.location.hash = "#/costs";
  serve({
    "/api/meta": () => ok(meta),
    "/api/costs": (url) => {
      const service = url.searchParams.get("service");
      const byService = url.searchParams.get("group_by") === "service";
      return ok({
        total: {
          cost_amount: service === "EC2" ? "150" : "168",
          missing_count: 0,
          observed_count: 10,
          last_observed_date: "2025-12-10",
        },
        row_count: 1,
        rows: byService
          ? [{ service_name: "EC2", cost_amount: "150" }]
          : [{ usage_date: "2025-12-01", cost_amount: "17", missing_count: 0 }],
      });
    },
  });
  render(<App />);
  expect(await screen.findByText(/168,00/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Service"), {
    target: { value: "EC2" },
  });
  expect(
    await screen.findByText("Coût facturé sur la période"),
  ).toBeInTheDocument();
  await screen.findAllByText(/150,00/);
  expect(screen.queryByText(/168,00/)).not.toBeInTheDocument();
  expect(calls.some((call) => call.includes("service=EC2"))).toBe(true);
  expect(
    calls.some((call) => call.includes("start=2025-12-01&end=2025-12-10")),
  ).toBe(true);
});

test("anomalies page handles an empty result", async () => {
  window.location.hash = "#/anomalies";
  serve({
    "/api/meta": () => ok(meta),
    "/api/anomalies": () =>
      ok({
        open_count: 0,
        row_count: 0,
        through: "2025-12-10",
        limit: "Synthetic labels only.",
        rows: [],
        evaluation: {},
      }),
  });
  render(<App />);
  expect(
    await screen.findByText("Aucune anomalie détectée pour ces filtres."),
  ).toBeInTheDocument();
});

test("assistant separates computed results from the explanation", async () => {
  window.location.hash = "#/assistant";
  serve({
    "/api/chat": () => ({
      body: {
        session_id: "a".repeat(32),
        provider: "mock",
        explanation: "Total billed cost: 168 USD. [SYNTHETIC/DEMO]",
        error: null,
        unverified_numbers: [],
        tool_results: [
          {
            tool: "run_athena_query",
            ok: true,
            error: null,
            detail: null,
            data: { cost_amount: "168" },
            period: { start: "2025-12-01", end: "2025-12-10" },
            provenance,
            path: "A",
            template: "total_spend",
          },
        ],
      },
    }),
  });
  render(<App />);
  fireEvent.change(screen.getByLabelText("Votre question"), {
    target: { value: "Total ce mois ?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
  expect(await screen.findByText("Explication (LLM)")).toBeInTheDocument();
  expect(screen.getByText("Résultat calculé")).toBeInTheDocument();
  expect(screen.getByText(/modèle SQL « total_spend »/)).toBeInTheDocument();
});
