import { useState, type FormEvent } from "react";
import { askAssistant, type ChatAnswer } from "../api";

type Turn = { question: string; answer: ChatAnswer | null; failed?: boolean };
const EXAMPLES = [
  "Quel est le coût total ce mois ?",
  "Top 3 services in November 2025",
  "Va-t-on dépasser le budget en fin de mois ?",
  "Quelles anomalies ont été détectées ?",
];
const ERRORS: Record<string, string> = {
  insufficient_data: "Données insuffisantes",
  unauthorized: "Non autorisé",
  query_rejected: "Requête refusée par le validateur SQL",
  tool_failed: "Échec d’un outil",
  model_unavailable: "Modèle indisponible",
  limit_exceeded: "Limite d’étapes dépassée",
};

export default function Assistant() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [session, setSession] = useState<string | null>(null);

  async function send(text: string) {
    const asked = text.trim();
    if (!asked || busy) return;
    setBusy(true);
    setQuestion("");
    setTurns((previous) => [...previous, { question: asked, answer: null }]);
    try {
      const answer = await askAssistant(asked, session);
      setSession(answer.session_id);
      setTurns((previous) => [
        ...previous.slice(0, -1),
        { question: asked, answer },
      ]);
    } catch {
      setTurns((previous) => [
        ...previous.slice(0, -1),
        { question: asked, answer: null, failed: true },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Assistant</h1>
      <p className="lead">
        Les chiffres proviennent d’outils exécutés par le serveur ; le texte de
        l’assistant ne fait que les expliquer. Fournisseur local : mock
        déterministe.
      </p>
      <div className="examples">
        {EXAMPLES.map((example) => (
          <button
            key={example}
            onClick={() => void send(example)}
            disabled={busy}
          >
            {example}
          </button>
        ))}
      </div>
      <ol className="chat" aria-live="polite">
        {turns.map((turn, index) => (
          <li key={index}>
            <p className="question">{turn.question}</p>
            {turn.failed && (
              <p role="alert">Le service assistant ne répond pas.</p>
            )}
            {!turn.failed && !turn.answer && <p role="status">Analyse…</p>}
            {turn.answer && (
              <div className="answer">
                {turn.answer.error && (
                  <p className="notice error">
                    <strong>
                      {ERRORS[turn.answer.error] ?? turn.answer.error}
                    </strong>
                  </p>
                )}
                <p>
                  <span className="tag">Explication (LLM)</span>{" "}
                  {turn.answer.explanation}
                </p>
                {turn.answer.unverified_numbers.length > 0 && (
                  <p className="notice error">
                    Chiffres non étayés retirés :{" "}
                    {turn.answer.unverified_numbers.join(", ")}
                  </p>
                )}
                {turn.answer.tool_results.map((result, position) => (
                  <details key={position}>
                    <summary>
                      <span className="tag">Résultat calculé</span>{" "}
                      {result.tool}
                      {result.template
                        ? ` · modèle SQL « ${result.template} »`
                        : ""}
                      {result.path === "B" ? " · SQL généré puis validé" : ""}
                      {result.ok ? "" : ` · ${result.error} (${result.detail})`}
                    </summary>
                    {result.period && (
                      <p className="hint">
                        Période :{" "}
                        {Object.values(result.period)
                          .filter(Boolean)
                          .join(" → ")}
                        {result.provenance &&
                          ` · source ${result.provenance.label}`}
                        {result.truncated && " · résultat tronqué"}
                      </p>
                    )}
                    <pre>{JSON.stringify(result.data, null, 2)}</pre>
                  </details>
                ))}
              </div>
            )}
          </li>
        ))}
      </ol>
      <form
        className="ask"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void send(question);
        }}
      >
        <label htmlFor="question">Votre question</label>
        <input
          id="question"
          value={question}
          maxLength={1000}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Ex. : coût d’EC2 le mois dernier"
        />
        <button type="submit" disabled={busy || !question.trim()}>
          Envoyer
        </button>
      </form>
    </>
  );
}
