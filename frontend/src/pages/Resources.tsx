import { buildUrl, useApi } from "../api";
import { Async, Empty, ProvenanceLine, Tile } from "../components/Common";
import { percent, usd } from "../format";

type Data = {
  inventory: {
    resource_id: string;
    resource_type: string;
    account_id: string;
    region: string | null;
    state: string | null;
    snapshot_date: string;
    cloudformation_stack_id: string | null;
  }[];
  k8s_usage: {
    usage_date: string;
    namespace: string;
    workload: string;
    allocated_cost_amount: string | null;
    cpu_request_utilization: number | null;
  }[];
  recommendations: {
    recommendation_id: string;
    resource_id: string;
    finding_type: string;
    expected_monthly_savings: string | null;
    risk_score: string | null;
    proposal_status: string;
    environment: string | null;
    evidence: { blocks: string[] };
  }[];
  potential_monthly_savings_estimate: string | null;
  savings_note: string;
};
const STATUS: Record<string, string> = {
  new: "● nouvelle",
  needs_review: "◐ à examiner",
  blocked: "⛔ bloquée",
  approved: "✔ approuvée",
  executed: "✔ exécutée",
  verified: "✔ vérifiée",
  rejected: "✖ rejetée",
};

export default function Resources() {
  const [result, reload] = useApi<Data>(buildUrl("/resources"));
  return (
    <>
      <h1>Ressources et optimisation</h1>
      <Async result={result} reload={reload}>
        {(data, provenance) => (
          <>
            <section className="tiles" aria-label="Optimisation">
              <Tile
                label="Économies mensuelles potentielles"
                value={usd(data.potential_monthly_savings_estimate)}
                note={data.savings_note}
              />
              <Tile
                label="Recommandations"
                value={String(data.recommendations.length)}
                note="Mode dry-run : aucune modification AWS"
              />
            </section>
            <section className="panel">
              <h2>Recommandations d’optimisation</h2>
              {data.recommendations.length === 0 ? (
                <Empty>
                  Aucune recommandation disponible. Lancez l’agent en dry-run
                  pour en générer.
                </Empty>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Ressource</th>
                      <th>Constat</th>
                      <th>Env.</th>
                      <th className="num">Économie estimée / mois</th>
                      <th className="num">Risque</th>
                      <th>Statut</th>
                      <th>Motifs de blocage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recommendations.map((row) => (
                      <tr key={row.recommendation_id}>
                        <td>{row.resource_id}</td>
                        <td>{row.finding_type}</td>
                        <td>{row.environment ?? "inconnu"}</td>
                        <td className="num">
                          {usd(row.expected_monthly_savings)}
                        </td>
                        <td className="num">{row.risk_score ?? "N/D"} / 100</td>
                        <td>
                          {STATUS[row.proposal_status] ?? row.proposal_status}
                        </td>
                        <td>{row.evidence.blocks.join(", ") || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
            <section className="panel">
              <h2>Inventaire des ressources</h2>
              {data.inventory.length === 0 ? (
                <Empty>Aucune ressource dans le snapshot.</Empty>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Ressource</th>
                      <th>Type</th>
                      <th>Compte</th>
                      <th>État</th>
                      <th>Stack CloudFormation</th>
                      <th>Snapshot</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.inventory.map((row) => (
                      <tr key={`${row.resource_id}-${row.snapshot_date}`}>
                        <td>{row.resource_id}</td>
                        <td>{row.resource_type}</td>
                        <td>{row.account_id}</td>
                        <td>{row.state ?? "N/D"}</td>
                        <td>{row.cloudformation_stack_id ?? "non gérée"}</td>
                        <td>{row.snapshot_date}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
            <section className="panel">
              <h2>Usage Kubernetes (allocation estimée)</h2>
              {data.k8s_usage.length === 0 ? (
                <Empty>Aucune mesure Kubernetes visible.</Empty>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Namespace / workload</th>
                      <th className="num">Coût alloué</th>
                      <th className="num">CPU utilisé / demandé</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.k8s_usage.map((row) => (
                      <tr
                        key={`${row.usage_date}-${row.namespace}-${row.workload}`}
                      >
                        <td>{row.usage_date}</td>
                        <td>
                          {row.namespace} / {row.workload}
                        </td>
                        <td className="num">
                          {usd(row.allocated_cost_amount)}
                        </td>
                        <td className="num">
                          {percent(
                            row.cpu_request_utilization === null
                              ? null
                              : row.cpu_request_utilization * 100,
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <p className="hint">
                Allocation OpenCost estimée : jamais ajoutée à la facture AWS.
              </p>
            </section>
            <ProvenanceLine provenance={provenance} />
          </>
        )}
      </Async>
    </>
  );
}
