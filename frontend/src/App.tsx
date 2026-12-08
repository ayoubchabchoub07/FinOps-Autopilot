import { useEffect, useState, type ReactNode } from "react";
import Anomalies from "./pages/Anomalies";
import Assistant from "./pages/Assistant";
import CostExplorer from "./pages/CostExplorer";
import ForecastBudgets from "./pages/ForecastBudgets";
import Overview from "./pages/Overview";
import Resources from "./pages/Resources";

const PAGES: { id: string; label: string; view: () => ReactNode }[] = [
  { id: "overview", label: "Vue d’ensemble", view: () => <Overview /> },
  { id: "costs", label: "Explorateur de coûts", view: () => <CostExplorer /> },
  {
    id: "forecast",
    label: "Prévisions et budgets",
    view: () => <ForecastBudgets />,
  },
  { id: "anomalies", label: "Anomalies", view: () => <Anomalies /> },
  {
    id: "resources",
    label: "Ressources et optimisation",
    view: () => <Resources />,
  },
  { id: "assistant", label: "Assistant", view: () => <Assistant /> },
];

function currentPage(): string {
  const id = window.location.hash.replace("#/", "");
  return PAGES.some((page) => page.id === id) ? id : "overview";
}

export default function App() {
  const [page, setPage] = useState(currentPage);
  useEffect(() => {
    const onChange = () => setPage(currentPage());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  const active = PAGES.find((entry) => entry.id === page) ?? PAGES[0];
  return (
    <div className="viz-root shell">
      <header>
        <a className="brand" href="#/overview">
          FinOps Autopilot
        </a>
        <span className="badge" title="Données synthétiques de démonstration">
          LOCAL · SYNTHETIC/DEMO
        </span>
      </header>
      <nav aria-label="Navigation principale">
        {PAGES.map((entry) => (
          <a
            key={entry.id}
            href={`#/${entry.id}`}
            aria-current={entry.id === page ? "page" : undefined}
          >
            {entry.label}
          </a>
        ))}
        <a href="/grafana/">Grafana ↗</a>
      </nav>
      <main>{active.view()}</main>
      <footer>
        FinOps Autopilot · environnement local · aucune donnée AWS réelle
      </footer>
    </div>
  );
}
