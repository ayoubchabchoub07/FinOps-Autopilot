import { useState } from "react";
import { buildUrl, useApi } from "../api";
import { Async, Empty, ProvenanceLine, Tile } from "../components/Common";
import Filters, { type FilterState, type Meta } from "../components/Filters";
import { percent, usd } from "../format";

type Score = {
  precision: number | null;
  recall: number | null;
  f1: number | null;
  labelled_anomalies: number;
  fp: number;
};
type Data = {
  open_count: number;
  row_count: number;
  through: string;
  limit: string;
  rows: {
    event_id: string;
    usage_date: string;
    account_id: string;
    service_name: string;
    actual_cost: string;
    expected_cost: string;
    deviation: string;
    deviation_pct: string | null;
    severity: string;
    status: string;
  }[];
  evaluation: Record<string, { threshold: number; test: Score }>;
};
const SEVERITY: Record<string, string> = {
  critical: "⛔ critique",
  high: "▲ élevée",
  medium: "● moyenne",
  low: "○ faible",
};

function List({ meta }: { meta: Meta }) {
  const [filters, setFilters] = useState<FilterState>({
    start: meta.first_date ?? "",
    end: meta.as_of,
    service: "",
    account: "",
  });
  const [result, reload] = useApi<Data>(buildUrl("/anomalies", filters));
  const ratio = (value: number | null) =>
    percent(value === null ? null : value * 100);
  return (
    <>
      <Filters meta={meta} value={filters} onChange={setFilters} />
      <Async result={result} reload={reload}>
        {(data, provenance) => (
          <>
            <section className="tiles" aria-label="Anomalies">
              <Tile
                label="Anomalies ouvertes"
                value={String(data.open_count)}
                note={`Jusqu’au ${data.through}`}
              />
            </section>
            {data.rows.length === 0 ? (
              <Empty>Aucune anomalie détectée pour ces filtres.</Empty>
            ) : (
              <section className="panel">
                <h2>Événements détectés</h2>
                <table>
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Service</th>
                      <th>Compte</th>
                      <th className="num">Observé</th>
                      <th className="num">Attendu</th>
                      <th className="num">Écart</th>
                      <th>Sévérité</th>
                      <th>Statut</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((row) => (
                      <tr key={row.event_id}>
                        <td>{row.usage_date}</td>
                        <td>{row.service_name}</td>
                        <td>{row.account_id}</td>
                        <td className="num">{usd(row.actual_cost)}</td>
                        <td className="num">{usd(row.expected_cost)}</td>
                        <td className="num">
                          {usd(row.deviation)} ({percent(row.deviation_pct)})
                        </td>
                        <td>{SEVERITY[row.severity] ?? row.severity}</td>
                        <td>{row.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
            <section className="panel">
              <h2>Évaluation des détecteurs (jeu de test séparé)</h2>
              <table>
                <thead>
                  <tr>
                    <th>Détecteur</th>
                    <th className="num">Précision</th>
                    <th className="num">Rappel</th>
                    <th className="num">F1</th>
                    <th className="num">Faux positifs</th>
                    <th className="num">Anomalies injectées</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(data.evaluation).map(([name, entry]) => (
                    <tr key={name}>
                      <td>{name}</td>
                      <td className="num">{ratio(entry.test.precision)}</td>
                      <td className="num">{ratio(entry.test.recall)}</td>
                      <td className="num">{ratio(entry.test.f1)}</td>
                      <td className="num">{entry.test.fp}</td>
                      <td className="num">{entry.test.labelled_anomalies}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="hint">{data.limit}</p>
            </section>
            <ProvenanceLine provenance={provenance} />
          </>
        )}
      </Async>
    </>
  );
}

export default function Anomalies() {
  const [meta, reload] = useApi<Meta>(buildUrl("/meta"));
  return (
    <>
      <h1>Anomalies</h1>
      <Async result={meta} reload={reload}>
        {(data) => <List meta={data} />}
      </Async>
    </>
  );
}
