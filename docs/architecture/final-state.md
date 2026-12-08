# Architecture réelle au 8 décembre 2026

Ce schéma montre ce qui **fonctionne** et ce qui est seulement **préparé**. Rien ne
tourne sur AWS.

```text
FONCTIONNE EN LOCAL (données SYNTHETIC/DEMO)
  générateur synthétique + fixtures locales (public, CUR, OpenCost, inventaire)
        |  data.adapters            -> data/raw/        objets immuables
        v
  Spark local (conteneur)           -> CLEAN  Parquet + quarantine + rapport qualité
        v
  Spark local (conteneur)           -> CURATED Parquet, 6 tables, catalogue, budgets DEMO
        v
  DuckDB (snapshot vérifié)  <----  data.analytics.kpis : une seule définition des KPI
        |                 \
        v                  v
  ml.run (pandas, Prophet, XGBoost, scikit-learn)     agent (dry-run, inventaire DEMO)
   -> ml_forecast, ml_anomalies, métriques, figures    -> recommandations
        \                  /
         v                v
  FastAPI  ---------------------------------------  nginx 127.0.0.1:18000
   KPI, coûts, prévisions, anomalies, budgets,        |-- React (5 pages + assistant)
   ressources, chat (LLM mock + validateur SQL)       `-- Grafana OSS (plugin Infinity -> API)

PRÉPARÉ, JAMAIS EXÉCUTÉ
  CloudFormation : foundation, data, pipeline, ml, ai, app, demo-optimizable
     validés par cfn-lint et cfn-guard, non déployés
  GitHub Actions : preview-infra et deploy-manual écrits, jamais lancés
  Adaptateur Bedrock Converse : testé contre un faux client seulement
  Flux PR -> Change Set -> approbation de l'agent : testé sur doubles seulement

ABSENT
  S3, Glue, Athena, Step Functions, SageMaker, ECS, Bedrock réels
  données AWS réelles (CUR), OpenCost sur un cluster, validation sur données publiques
```

## Correspondance avec la cible du plan (§4)

| Bloc cible | Réalisé par | État |
|---|---|---|
| Sources | générateur + fixtures | local |
| Data lake S3 | dossiers `.local/` et `data/raw/` | local |
| Glue PySpark | même code PySpark, conteneur local | local ; Glue non exécuté |
| Athena | DuckDB sur les mêmes Parquet | local ; Athena non exécuté |
| EventBridge + Step Functions | `scripts/pipeline.py` | local ; définitions AWS écrites |
| SageMaker | `ml.run` sur le poste | local ; SageMaker non exécuté |
| ECS Fargate | Docker Compose | local ; template écrit |
| Bedrock Converse | fournisseur mock déterministe | local ; adaptateur non éprouvé |
| Agent GitOps | portes de politique + doubles | local ; aucune PR réelle |

Détail par batch : [progression](../../FINOPS_IMPLEMENTATION_PLAN.md#16-checklist-de-gouvernance-et-progression).
