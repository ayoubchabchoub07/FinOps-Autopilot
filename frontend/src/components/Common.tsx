import type { ReactNode } from "react";
import type { Loaded, Provenance } from "../api";
import { toNumber, usd } from "../format";

export function Async<T>({
  result,
  reload,
  children,
}: {
  result: Loaded<T>;
  reload: () => void;
  children: (data: T, provenance: Provenance) => ReactNode;
}) {
  if (result.state === "loading")
    return <p role="status">Chargement des données…</p>;
  if (result.state === "error") {
    const pipeline = result.code === "data_unavailable";
    return (
      <div className="notice error" role="alert">
        <strong>
          {pipeline
            ? "Les données du pipeline local sont indisponibles."
            : result.code === "unauthorized"
              ? "Accès non autorisé à ce périmètre."
              : "Le service de données ne répond pas."}
        </strong>
        <p>
          {pipeline
            ? "Aucun chiffre n'est affiché tant que le snapshot CURATED et le run ML ne sont pas lisibles."
            : "Vérifiez que les services locaux sont démarrés."}{" "}
          <code>{result.reason}</code>
        </p>
        <button onClick={reload}>Réessayer</button>
      </div>
    );
  }
  return <>{children(result.data, result.provenance)}</>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="notice empty">{children}</p>;
}

export function Tile({
  label,
  value,
  note,
  tone,
}: {
  label: string;
  value: string;
  note?: ReactNode;
  tone?: "warn" | "ok";
}) {
  return (
    <article className="tile">
      <p className="tile-label">{label}</p>
      <p className="tile-value">{value}</p>
      {note && <p className={`tile-note ${tone ?? ""}`}>{note}</p>}
    </article>
  );
}

/** Ranked horizontal bars with the value written beside each bar. */
export function BarList({
  rows,
}: {
  rows: { name: string; value: string | null }[];
}) {
  const max = Math.max(...rows.map((row) => toNumber(row.value) ?? 0), 0);
  return (
    <ul className="bars">
      {rows.map((row) => {
        const value = toNumber(row.value);
        return (
          <li key={row.name} title={`${row.name} : ${usd(row.value)}`}>
            <span className="bar-name">{row.name}</span>
            <span className="bar-track">
              <span
                className="bar-fill"
                style={{
                  width: `${value && max > 0 ? Math.max((value / max) * 100, 1) : 0}%`,
                }}
              />
            </span>
            <span className="bar-value">{usd(row.value)}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function ProvenanceLine({ provenance }: { provenance: Provenance }) {
  return (
    <p className="provenance">
      Source : <strong>{provenance.label}</strong> ({provenance.data_source}/
      {provenance.adapter}) · {provenance.currency}, base{" "}
      {provenance.cost_basis} · snapshot{" "}
      {provenance.curated_run_id?.slice(0, 10) ?? "N/D"}
      {provenance.model_version &&
        ` · modèle ${provenance.model_version}, prévision générée le ${provenance.forecast_generated_at}`}
    </p>
  );
}
