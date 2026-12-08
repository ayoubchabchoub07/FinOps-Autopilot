# Dossier d'évaluation ML (B06)

Toutes les valeurs proviennent du run
`10c2cb552bdee57f86773b8e3290704a22a32eca36a76c3ef41a4d5719b596fd`, sur données
**SYNTHETIC/DEMO**. Analyse et limites : [preuves B06](../evidence/B06.md).

| Fichier | Contenu |
|---|---|
| [comparison.csv](comparison.csv) | MAE, RMSE, MAPE, WAPE par modèle et par jeu |
| [anomaly_metrics.json](anomaly_metrics.json) | seuils, précision, rappel, F1 des deux détecteurs |
| [forecast_vs_actual.png](forecast_vs_actual.png) | prévu contre observé, première fenêtre de test |
| [model_comparison.png](model_comparison.png) | WAPE de test par modèle |

## Données

- Source : générateur synthétique B02, graine 42, licence CC0-1.0 pour les données générées.
- 2 190 observations, 2025-01-01 à 2025-12-31, 2 comptes × 3 services.
- Découpage chronologique scellé en B02 : entraînement jusqu'au 2025-08-07, validation
  jusqu'au 2025-10-19, test jusqu'au 2025-12-31.
- Validation sur données publiques indépendantes : **non disponible** (G01 ouvert).

## Reproduire

```powershell
python scripts/pipeline.py
python -m ml.verify_metrics .local/ml-output/runs/<run_id>
```

Le run complet contient aussi `predictions.csv` (toutes les prédictions de backtesting),
`metrics.json` (métriques par série), `ml_forecast.json` et `ml_anomalies.json`. Il reste
dans `.local/ml-output/`, ignoré par Git.
