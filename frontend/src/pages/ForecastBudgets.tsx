import { useState } from "react";
import { buildUrl, useApi } from "../api";
import { Async, Empty, ProvenanceLine, Tile } from "../components/Common";
import Filters, { type FilterState, type Meta } from "../components/Filters";
import LineChart from "../components/LineChart";
import { percent, toNumber, usd } from "../format";

type Metrics = { wape: number | null; mae: number | null; rmse: number | null };
type Forecast = {
  cutoff: string;
  history: {
    usage_date: string;
    cost_amount: string | null;
    missing_count: number;
  }[];
  forecast: {
    target_date: string;
    predicted_cost: string;
    prediction_lower: string | null;
    prediction_upper: string | null;
  }[];
  next_30_days_total: string;
  end_of_month: {
    month_end: string;
    forecast_eom: string | null;
    forecast_eom_incomplete_actuals: { forecast_eom: string | null } | null;
    mtd: { cost_amount: string | null };
    reason: string | null;
  };
  model: {
    selected: string;
    version: string;
    best_baseline: string;
    advanced_model_beats_baseline: boolean;
    test_metrics: Record<string, Metrics>;
    interval_coverage: {
      nominal: number;
      observed_test_coverage: number | null;
    };
    external_validation: string;
  };
};
type Budgets = {
  rows: {
    period_month: string;
    actual_cost: string | null;
    budget_amount: string | null;
    month_complete: boolean;
    actual_minus_budget: string | null;
    forecast_eom: string | null;
    forecast_budget_variance: string | null;
  }[];
  comparable_scope: boolean;
};

function ForecastView({ meta }: { meta: Meta }) {
  const [filters, setFilters] = useState<FilterState>({
    start: "",
    end: "",
    service: "",
    account: "",
  });
  const [result, reload] = useApi<Forecast>(
    buildUrl("/forecast", {
      service: filters.service,
      account: filters.account,
    }),
  );
  return (
    <>
      <Filters
        meta={meta}
        value={filters}
        onChange={setFilters}
        dates={false}
      />
      <Async result={result} reload={reload}>
        {(data, provenance) => {
          if (data.forecast.length === 0)
            return <Empty>Aucune prévision pour ces filtres.</Empty>;
          const eom = data.end_of_month;
          const estimate =
            eom.forecast_eom ??
            eom.forecast_eom_incomplete_actuals?.forecast_eom;
          const banded = data.forecast.every(
            (row) => row.prediction_lower !== null,
          );
          return (
            <>
              <section className="tiles" aria-label="Prévisions">
                <Tile
                  label={`Fin de mois (${eom.month_end})`}
                  value={usd(estimate)}
                  note={
                    eom.forecast_eom
                      ? `Réalisé ${usd(eom.mtd.cost_amount)} + jours restants`
                      : `Estimation : ${eom.reason ?? "N/D"}`
                  }
                />
                <Tile
                  label="30 prochains jours"
                  value={usd(data.next_30_days_total)}
                  note={`${data.forecast[0].target_date} → ${data.forecast[data.forecast.length - 1].target_date}`}
                />
                <Tile
                  label="Modèle retenu"
                  value={data.model.selected}
                  note={
                    data.model.advanced_model_beats_baseline
                      ? `Meilleur que la baseline ${data.model.best_baseline} en validation`
                      : "La baseline reste la meilleure : aucun modèle avancé ne la dépasse"
                  }
                />
              </section>
              <section className="panel">
                <h2>Observé et prévu</h2>
                <LineChart
                  label="Coût observé puis prévu"
                  band={
                    banded
                      ? data.forecast.map((row) => ({
                          x: row.target_date,
                          low: Number(row.prediction_lower),
                          high: Number(row.prediction_upper),
                        }))
                      : undefined
                  }
                  series={[
                    {
                      name: "Observé",
                      color: "var(--series-1)",
                      points: data.history.map((row) => ({
                        x: row.usage_date,
                        y: row.missing_count ? null : toNumber(row.cost_amount),
                      })),
                    },
                    {
                      name: "Prévu",
                      color: "var(--series-2)",
                      dashed: true,
                      points: data.forecast.map((row) => ({
                        x: row.target_date,
                        y: toNumber(row.predicted_cost),
                      })),
                    },
                  ]}
                />
                <p className="hint">
                  Les jours dont une observation manque interrompent la courbe
                  (jamais tracés à zéro). Prévision générée avec les seules
                  observations jusqu’au {data.cutoff}. Bande : enveloppe
                  empirique calibrée en validation (nominal{" "}
                  {percent(data.model.interval_coverage.nominal * 100)}, observé
                  en test{" "}
                  {percent(
                    data.model.interval_coverage.observed_test_coverage === null
                      ? null
                      : data.model.interval_coverage.observed_test_coverage *
                          100,
                  )}
                  ).
                </p>
              </section>
              <section className="panel">
                <h2>Comparaison des modèles (jeu de test, horizon 30 jours)</h2>
                <table>
                  <thead>
                    <tr>
                      <th>Modèle</th>
                      <th className="num">WAPE</th>
                      <th className="num">MAE</th>
                      <th className="num">RMSE</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(data.model.test_metrics)
                      .sort((a, b) => (a[1].wape ?? 9) - (b[1].wape ?? 9))
                      .map(([name, metrics]) => (
                        <tr key={name}>
                          <td>
                            {name}
                            {name === data.model.selected && " (retenu)"}
                          </td>
                          <td className="num">
                            {percent(
                              metrics.wape === null ? null : metrics.wape * 100,
                            )}
                          </td>
                          <td className="num">{usd(metrics.mae)}</td>
                          <td className="num">{usd(metrics.rmse)}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
                <p className="hint">
                  Validation externe : {data.model.external_validation}
                </p>
              </section>
              <ProvenanceLine provenance={provenance} />
            </>
          );
        }}
      </Async>
    </>
  );
}

function BudgetTable() {
  const [result, reload] = useApi<Budgets>(buildUrl("/budgets"));
  return (
    <section className="panel">
      <h2>Budgets mensuels</h2>
      <Async result={result} reload={reload}>
        {(data) =>
          data.rows.every((row) => row.budget_amount === null) ? (
            <Empty>
              Aucun budget comparable n’est configuré pour ce périmètre. Aucune
              valeur n’est inventée.
            </Empty>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Mois</th>
                  <th className="num">Réalisé</th>
                  <th className="num">Budget</th>
                  <th className="num">Écart</th>
                  <th>Nature</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row) => {
                  const gap = row.month_complete
                    ? row.actual_minus_budget
                    : row.forecast_budget_variance;
                  const over = (toNumber(gap) ?? 0) > 0;
                  return (
                    <tr key={row.period_month}>
                      <td>{row.period_month}</td>
                      <td className="num">{usd(row.actual_cost)}</td>
                      <td className="num">{usd(row.budget_amount)}</td>
                      <td
                        className={`num ${gap === null ? "" : over ? "warn" : "ok"}`}
                      >
                        {gap === null
                          ? "N/D"
                          : `${over ? "▲" : "▼"} ${usd(gap)}`}
                      </td>
                      <td>
                        {row.month_complete
                          ? "Réalisé − budget"
                          : `Prévision fin de mois (${usd(row.forecast_eom)}) − budget`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )
        }
      </Async>
    </section>
  );
}

export default function ForecastBudgets() {
  const [meta, reload] = useApi<Meta>(buildUrl("/meta"));
  return (
    <>
      <h1>Prévisions et budgets</h1>
      <Async result={meta} reload={reload}>
        {(data) => <ForecastView meta={data} />}
      </Async>
      <BudgetTable />
    </>
  );
}
