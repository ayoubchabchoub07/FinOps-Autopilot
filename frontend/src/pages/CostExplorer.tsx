import { useState } from "react";
import { buildUrl, useApi } from "../api";
import {
  Async,
  BarList,
  Empty,
  ProvenanceLine,
  Tile,
} from "../components/Common";
import Filters, { type FilterState, type Meta } from "../components/Filters";
import LineChart from "../components/LineChart";
import { monthStart, toNumber, usd } from "../format";

type Total = {
  cost_amount: string | null;
  missing_count: number | null;
  observed_count: number | null;
  last_observed_date: string | null;
};
type Costs<Row> = { total: Total; rows: Row[]; row_count: number };
type Day = {
  usage_date: string;
  cost_amount: string | null;
  missing_count: number;
};
type ByService = { service_name: string; cost_amount: string | null };

function Explorer({ meta }: { meta: Meta }) {
  const [filters, setFilters] = useState<FilterState>({
    start: monthStart(meta.as_of),
    end: meta.as_of,
    service: "",
    account: "",
  });
  const query = {
    start: filters.start,
    end: filters.end,
    service: filters.service,
    account: filters.account,
    page_size: 1000,
  };
  const [daily, reloadDaily] = useApi<Costs<Day>>(
    buildUrl("/costs", { ...query, group_by: "day" }),
  );
  const [services] = useApi<Costs<ByService>>(
    buildUrl("/costs", { ...query, group_by: "service" }),
  );
  return (
    <>
      <Filters meta={meta} value={filters} onChange={setFilters} />
      <Async result={daily} reload={reloadDaily}>
        {(data, provenance) =>
          data.rows.length === 0 ? (
            <Empty>
              Aucune donnée de coût pour cette période et ces filtres.
            </Empty>
          ) : (
            <>
              <section className="tiles" aria-label="Total de la période">
                <Tile
                  label="Coût facturé sur la période"
                  value={usd(data.total.cost_amount)}
                  note={
                    data.total.missing_count
                      ? `${data.total.missing_count} observation(s) manquante(s) exclue(s)`
                      : `${data.total.observed_count} observations`
                  }
                />
              </section>
              <section className="panel">
                <h2>Coût quotidien</h2>
                <LineChart
                  label="Coût quotidien facturé"
                  series={[
                    {
                      name: "Coût observé",
                      color: "var(--series-1)",
                      points: data.rows.map((row) => ({
                        x: row.usage_date,
                        y: row.missing_count ? null : toNumber(row.cost_amount),
                      })),
                    },
                  ]}
                />
                <p className="hint">
                  Les jours comportant une observation manquante interrompent la
                  courbe : ils ne sont pas tracés à zéro.
                </p>
              </section>
              {services.state === "ready" && (
                <section className="panel">
                  <h2>Répartition par service</h2>
                  <BarList
                    rows={services.data.rows.map((row) => ({
                      name: row.service_name,
                      value: row.cost_amount,
                    }))}
                  />
                </section>
              )}
              <section className="panel">
                <h2>Détail par jour</h2>
                <table>
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th className="num">Coût</th>
                      <th className="num">Manquants</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((row) => (
                      <tr key={row.usage_date}>
                        <td>{row.usage_date}</td>
                        <td className="num">{usd(row.cost_amount)}</td>
                        <td className="num">{row.missing_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
              <ProvenanceLine provenance={provenance} />
            </>
          )
        }
      </Async>
    </>
  );
}

export default function CostExplorer() {
  const [meta, reload] = useApi<Meta>(buildUrl("/meta"));
  return (
    <>
      <h1>Explorateur de coûts</h1>
      <Async result={meta} reload={reload}>
        {(data) => <Explorer meta={data} />}
      </Async>
    </>
  );
}
