import { buildUrl, useApi } from "../api";
import {
  Async,
  BarList,
  Empty,
  ProvenanceLine,
  Tile,
} from "../components/Common";
import { toNumber, usd } from "../format";

type Eom = { forecast_eom: string | null; budget_variance: string | null };
export type OverviewData = {
  as_of: string;
  mtd: {
    cost_amount: string | null;
    last_observed_date: string | null;
    missing_count: number | null;
    last_ingested_at: string | null;
    actuals_complete: boolean;
  };
  forecast_eom: string | null;
  forecast_eom_incomplete_actuals: Eom | null;
  forecast_reason: string | null;
  budget: string | null;
  budget_variance: string | null;
  top_services: { service_name: string; cost_amount: string | null }[];
  open_anomalies: number | null;
  next_30_days_forecast: {
    total: string;
    first_target: string | null;
    last_target: string | null;
  } | null;
};

export default function Overview() {
  const [result, reload] = useApi<OverviewData>(buildUrl("/kpis/overview"));
  return (
    <Async result={result} reload={reload}>
      {(data, provenance) => {
        const partial = data.forecast_eom_incomplete_actuals;
        const eom = data.forecast_eom ?? partial?.forecast_eom ?? null;
        const variance =
          data.budget_variance ?? partial?.budget_variance ?? null;
        const over = (toNumber(variance) ?? 0) > 0;
        return (
          <>
            <h1>Vue d’ensemble</h1>
            <p className="lead">
              Situation au <strong>{data.as_of}</strong> · dernière observation
              de coût : {data.mtd.last_observed_date ?? "aucune"}
            </p>
            {data.mtd.cost_amount === null ? (
              <Empty>
                Aucun coût observé sur ce mois. Aucun chiffre n’est affiché.
              </Empty>
            ) : (
              <section className="tiles" aria-label="Indicateurs">
                <Tile
                  label="Dépense du mois (MTD)"
                  value={usd(data.mtd.cost_amount)}
                  note={
                    data.mtd.missing_count
                      ? `${data.mtd.missing_count} observation(s) manquante(s), non comptées comme zéro`
                      : "Couverture complète"
                  }
                />
                <Tile
                  label="Prévision fin de mois"
                  value={usd(eom)}
                  note={
                    data.forecast_eom
                      ? "Réalisé MTD + prévisions des jours restants"
                      : partial
                        ? "Estimation basse : des observations manquent dans le réalisé"
                        : `Indisponible (${data.forecast_reason ?? "pas de prévision"})`
                  }
                />
                <Tile
                  label="Écart au budget"
                  value={data.budget === null ? "N/D" : usd(variance)}
                  tone={variance === null ? undefined : over ? "warn" : "ok"}
                  note={
                    data.budget === null
                      ? "Aucun budget comparable configuré"
                      : `${over ? "▲ Dépassement prévu" : "▼ Sous le budget"} · budget ${usd(data.budget)}`
                  }
                />
                <Tile
                  label="Anomalies ouvertes"
                  value={
                    data.open_anomalies === null
                      ? "N/D"
                      : String(data.open_anomalies)
                  }
                  note="Événements distincts au statut ouvert"
                />
                <Tile
                  label="Prévision 30 prochains jours"
                  value={usd(data.next_30_days_forecast?.total)}
                  note={
                    data.next_30_days_forecast
                      ? `${data.next_30_days_forecast.first_target} → ${data.next_30_days_forecast.last_target} (≠ fin de mois)`
                      : "Aucun run de prévision"
                  }
                />
              </section>
            )}
            <section className="panel">
              <h2>Services les plus coûteux ce mois</h2>
              {data.top_services.length === 0 ? (
                <Empty>Aucun service observé sur la période.</Empty>
              ) : (
                <BarList
                  rows={data.top_services.map((row) => ({
                    name: row.service_name,
                    value: row.cost_amount,
                  }))}
                />
              )}
            </section>
            <ProvenanceLine provenance={provenance} />
          </>
        );
      }}
    </Async>
  );
}
