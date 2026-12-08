# FinOps-Autopilot
A cloud cost intelligence platform on AWS  FinOps Autopilot helps teams understand, forecast, and reduce their cloud spending. It collects AWS billing data and Kubernetes usage metrics, detects anomalies, predicts future costs, and answers the question “Why are my costs going up?” in plain language.

Cette description expose l'objectif du projet. Au 16 novembre 2026, B00 et B02
sont réalisés et **B01 a été intégré après B02**, sans modifier ses sources ni
ses preuves. FastAPI, React/Vite/TypeScript, Grafana et les contrôles locaux
fonctionnent. **B01 : PARTIAL** (déclenchement réel de CI sur PR non observé) ;
**B02 : PASS** après non-régression. **B03 : PASS** le 17 novembre 2026 :
contrats et ingestion RAW locale. **B04 : PASS** le 23 novembre 2026 :
normalisation PySpark RAW → CLEAN, quarantine et snapshots Parquet vérifiés localement.
B05 : agrégats CURATED, catalogue DuckDB et KPI communs ; voir les
[résultats exécutés](docs/evidence/B05.md).

**État au 8 décembre 2026 — la plateforme fonctionne entièrement en local, sur
données SYNTHETIC/DEMO. Aucun déploiement AWS n'a été effectué.**

| Batch | Statut | Preuve |
|---|---|---|
| B06 prévision et anomalies | PASS local | [B06](docs/evidence/B06.md) |
| B07 API, React, Grafana | PASS local | [B07](docs/evidence/B07.md) |
| B08 assistant et SQL sécurisé | PARTIAL : LLM mock, Bedrock non appelé | [B08](docs/evidence/B08.md) |
| B09 intégration locale | PASS local | [validation](docs/evidence/local-acceptance.md) |
| B10 CloudFormation et politiques | PASS : validé localement, non déployé | [B10](docs/evidence/B10.md) |
| B11–B13 intégration et opérations AWS | **BLOCKED** : pas de compte ni d'autorisation | [B11–B13](docs/evidence/B11-B13.md) |
| B14 agent : détection et risque | PASS en dry-run | [B14](docs/evidence/B14.md) |
| B15 agent : PR et Change Sets | PARTIAL : simulé sur doubles de test | [B15](docs/evidence/B15.md) |
| B16 validation finale | PARTIAL : dossier local, sans preuve AWS | [B16](docs/evidence/B16.md) |

**Passation AWS :** tout ce qui reste à faire demande un compte AWS. Les étapes, les
décisions préalables et le code encore à écrire sont dans le
[guide de déploiement](docs/operations/aws-deployment.md). Correctifs de sécurité du
8 décembre 2026 : [preuves](docs/evidence/ADR-015-revisions.md).

## Démarrage rapide — toute la plateforme en local

Prérequis : Python 3.13, uv, Node 22, Docker Desktop démarré. Sous PowerShell,
depuis la racine (remplacer `python` par `py` si `python` n'est pas dans le PATH) :

```powershell
python scripts/tasks.py setup       # dépendances Python (dont ML) et npm, secrets locaux
python scripts/pipeline.py          # RAW -> CLEAN -> CURATED -> ML -> agent ; écrit .env
python scripts/tasks.py dev         # API, Grafana, web
python scripts/acceptance.py        # 20 contrôles sur la stack démarrée
```

Application : <http://127.0.0.1:18000/>. La première exécution construit l'image Spark
(téléchargement d'environ 455 Mo). `pipeline.py --skip-spark` réutilise les snapshots
existants. Parcours de démonstration : [script de soutenance](docs/demo/defense-script.md).
Ce qui existe réellement : [schéma](docs/architecture/final-state.md).

Vérifications : `python scripts/tasks.py test`, `python scripts/etl.py test`,
`python scripts/policy.py` (CloudFormation, Guard, OPA — sans accès AWS).

## B01 — Lancer et vérifier le socle

Prérequis : Python 3.13, uv 0.12.2, Node 22 (>=22.12), npm, Docker Desktop
avec moteur Linux/Compose. Depuis la racine, sous PowerShell :

```powershell
python -m pip install uv==0.12.2
python scripts/tasks.py setup
python scripts/tasks.py dev
python scripts/tasks.py smoke
python scripts/tasks.py test
python scripts/tasks.py lint
python scripts/tasks.py format-check
python scripts/tasks.py typecheck
python scripts/tasks.py build
```

Interface : <http://127.0.0.1:18000/> ; Grafana :
<http://127.0.0.1:18000/grafana/>. Compte `finops-local`, mot de passe généré dans
le fichier privé ignoré `.local/secrets/grafana-admin-password`.
`setup` et `dev` préservent la configuration et le secret existants.
Arrêt sans supprimer les volumes : `python scripts/tasks.py down`.
Des wrappers PowerShell équivalents sont fournis dans `scripts/`.

- [Runbook local et contrat de readiness](docs/operations/local-runbook.md).
- [Preuves B01, résultats et fichiers livrés](docs/evidence/B01.md).
- [Choix locaux et décisions ouvertes — ADR-011](docs/adr/ADR-011-fondations-locales.md).

## B03 — Contrats et ingestion RAW locale

Les sept contrats du plan sont versionnés. Les adaptateurs synthétique/public et
les interfaces CUR/OpenCost/inventaire ne lisent que des fichiers locaux autorisés.
Les fixtures publiques et AWS sont **artificielles, DEMO** ; aucun connecteur
cloud réel ni validation externe n'est activé.

```powershell
python -m data.adapters --adapter public --manifest data/tests/fixtures/b03/public/manifest.json --raw-root data/raw
.venv/Scripts/python.exe -m pytest data/tests/b03 -q
```

Une recharge identique réutilise l'objet RAW et son reçu initial. Les sources
restent intactes ; les révisions ne sont jamais écrasées. Les sorties RAW sont
ignorées par Git. Cette commande réalise uniquement l'ingestion RAW ; CLEAN relève de B04.

- [Contrats, profils et unités](docs/data-contracts/contracts-v1.md).
- [Runbook RAW](docs/operations/raw-ingestion.md).
- [Preuves et limites B03](docs/evidence/B03.md).

## B04 — Normaliser RAW vers CLEAN

Spark 4.1.1, Python 3.13 et Java 17 s'exécutent dans une image locale verrouillée.
Docker doit être démarré ; aucun compte AWS ni Java sur le poste n'est nécessaire.

```powershell
python scripts/etl.py test
python scripts/etl.py run --raw-root data/raw --plan .local/b04-plan.json --output data/lake
```

Préparer la sélection selon le [runbook RAW → CLEAN](docs/operations/raw-to-clean.md).
Les révisions remplacent une partition logique complète ; un rejeu identique vérifie
et réutilise le snapshot. Le rapport trace les lignes acceptées, rejetées et supplantées.
Le seuil de qualité bloque CLEAN en présence de lignes invalides par défaut.

- [Tests et preuves B04](docs/evidence/B04.md).
- [Choix locaux et décisions futures — ADR-013](docs/adr/ADR-013-clean-spark-revisions.md).

## B02 — Générer et vérifier les données locales

Python standard uniquement, vérifié avec Python 3.13.5 ; aucune installation ni
connexion AWS nécessaire. Depuis la racine, sous PowerShell :

```powershell
python -m unittest discover -s data/tests -v
python -m data.generators.synthetic --config data/generators/demo_config.json --output data/generated/my-demo
Get-Content data/generated/my-demo/dataset_manifest.json -Encoding UTF8
```

Le dossier de sortie doit être nouveau. Résultat de l'exemple : 2 190 observations
`synthetic`/`DEMO` sur 12 mois, trois partitions chronologiques avec labels séparés
et manifeste SHA-256. Le test utilise une seed distincte mais reste synthétique :
**aucune validation externe réelle n'est disponible** pour les sources auditées.
Les données générées et téléchargements tiers sont ignorés par Git.

- [Audit public et verdicts](docs/data-contracts/public_dataset_audit.md).
- [Stratégie synthétique et contrat B02](docs/data-contracts/synthetic_strategy.md).
- [Preuves et compte rendu B02](docs/evidence/B02.md).

Pour refaire l'audit public (accès HTTPS nécessaire ; objets limités à 2 Mo,
URLs et commits épinglés, aucun appel AWS/BigQuery) :

```powershell
python -m data.audit.public_sources --audit-date 2026-11-16 --output docs/evidence/B02-public-sources.json
```

Adapter `--audit-date` à la date de la nouvelle inspection. Cette commande
remplace le rapport désigné ; les profils ne constituent pas une approbation G01.

## Documents de référence

- [Plan directeur](FINOPS_IMPLEMENTATION_PLAN.md) : exigences et batches.
- [État réel du dépôt](docs/architecture/current-state.md) : inventaire, environnement et blocages.
- [Registre des ADR](docs/adr/README.md) : D01–D15 et gates G01–G09.
- [Preuves B00](docs/evidence/B00.md) et [résultats des sondes locales](docs/evidence/B00-environment.json).
- [Configuration d'exemple](.env.example) : paramètres locaux consommés par Compose et champs réservés aux batches suivants.

Les deux PDF cités dans le plan sont absents du dépôt ; aucune lecture de leur
contenu original n'est revendiquée. Le plan fourni est la source de cadrage disponible.

## Examiner le dépôt sous Windows

Depuis la racine du dépôt, dans PowerShell :

```powershell
Get-Content -LiteralPath 'docs/architecture/current-state.md' -Encoding UTF8
git status --short --branch
git log --all --oneline
git diff --check
python --version
node --version
npm.cmd --version
docker --version
docker compose version
docker version
wsl --version
wsl --status
wsl --list --verbose
```

Ces commandes inspectent l'environnement ; elles ne démarrent pas la plateforme.
Le moteur Docker, indisponible lors de B00, a été démarré et utilisé pour les tests
B01. Les preuves historiques B00 restent conservées. Python 3.13 est vérifié
pour B01/B02 et Spark 4.1.1 dans le conteneur B04 ; la compatibilité ML reste à examiner.
`npm.cmd` évite de dépendre de la politique d'exécution du wrapper `npm.ps1`.

Le générateur B02 continue de lire son JSON de configuration, pas `.env`.
Les sorties de datasets, caches, sauvegardes, secrets et environnements locaux
sont ignorés par Git. Les fichiers B02 sont intégrés aux tests depuis leur
emplacement d'origine ; ils n'ont pas été déplacés ou réécrits.

CloudFormation reste l'IaC approuvée. Aucun template cloud ni workflow de
déploiement n'est ajouté par B01. AWS exige les gates du plan et une autorisation
explicite. B06 et les batches suivants attendent également cette autorisation.

## B05 — Produire CURATED et interroger les KPI

À partir d'un snapshot CLEAN B04 complet, sélectionné explicitement :

```powershell
python scripts/etl.py curate --clean-root .local/B04-output --clean-run-id <run_id_B04> --output .local/B05-output
```

Ce job écrit cinq tables métier et une table budgets, un catalogue de schémas,
des vues SQL et une réconciliation contrôlée. Les budgets sont vides par défaut.
Les sources, rôles, devises et bases restent distincts ; OpenCost n'est jamais ajouté
à la facture. DuckDB et ses dépendances sont installés par `uv sync --frozen`.

- [Lancement et requêtes Windows/Python](docs/operations/clean-to-curated.md).
- [Dimensions, SQL et formules KPI](docs/data-contracts/kpis.md).
- [Preuves B05](docs/evidence/B05.md) et [ADR-014](docs/adr/ADR-014-curated-kpis-catalogue.md).
