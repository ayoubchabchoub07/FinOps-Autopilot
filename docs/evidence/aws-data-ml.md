# Preuves AWS — données (stack `data`)

Relevé du 9 décembre 2026. Première exécution réelle sur AWS ; décisions dans
[ADR-005](../adr/ADR-005-activation-aws.md). Région `eu-north-1`, environnement `dev`.

## Ce qui a tourné

| Étape | Résultat |
|---|---|
| `py scripts/policy.py` | `"status": "PASS"`, 7 templates |
| Change Set `preview-a1fcdc246d89` sur `finops-autopilot-data-dev` | 7 ressources ajoutées, approuvé par l'utilisateur, `CREATE_COMPLETE` |
| Dépôt des objets RAW synthétiques (`aws s3 sync data/raw`) | 31 fichiers sous `raw/`, plan de sélection sous `runs/plans/latest.json` |
| `scripts/aws_publish_curated.py` sur le snapshot CURATED local `2cab042a…8283` | 116 fichiers déposés, 6 tables externes et 3 vues créées dans `finops_dev` |

Le template a été déployé au commit `a1fcdc2`, depuis le poste de travail, sans rôle de
service CloudFormation (la stack `foundation` n'existe pas encore).

## Totaux lus par Athena

Requête sur `v_daily_billed`, groupée par source et rôle :

| Source | Rôle | Année (USD) | Novembre (USD) |
|---|---|---:|---:|
| public | fixture | 11,25 | |
| synthetic | fixture | 12,50 | |
| synthetic | test | 55 960,83 | 22 241,95 |
| synthetic | train | 132 662,25 | |
| synthetic | validation | 53 298,04 | |

Les trois rôles synthétiques hors fixture totalisent **241 921,12 USD** et novembre
**22 241,95 USD** : ce sont les valeurs de référence de
[local-acceptance.md](local-acceptance.md).

## ETL sur Glue (stack `pipeline`)

| Étape | Résultat |
|---|---|
| Tests locaux sur l'image Spark 4.1.1 / Python 3.13 | 40 réussis, 1 ignoré (`data/tests/glue`, `b04`, `b05`) |
| Mêmes tests sur Spark 3.5.4 / Python 3.11 (Glue 5.0) | 16 échecs : `Column.try_cast` n'existe qu'à partir de Spark 4. D'où le passage du template à **Glue 6.0** |
| Change Set `preview-bf155b5fb64e-wip` sur `finops-autopilot-pipeline-dev` | 8 ressources ajoutées, approuvé par l'utilisateur, `CREATE_COMPLETE` |
| Exécution `manual-20261209-01` | Échec : le paquet de code n'incluait pas `data.contracts` |
| Exécution `manual-20261209-02` | Échec : les processus Python de Spark ne trouvaient pas le paquet |
| Exécution `manual-20261209-03` | `SUCCEEDED` : les deux jobs passent |

Résultat de l'exécution réussie :

- CLEAN `99026f3c…385e` : 2 195 lignes lues, 2 195 acceptées, 0 rejetée, statut `PASS`.
- CURATED `7a679936…4b5e` : mêmes nombres de lignes par table que le snapshot local,
  réconciliation `PASS` sur les trois agrégats de coût.
- Le snapshot a été retéléchargé, vérifié par `data.analytics.snapshots.verify`, puis
  enregistré dans Athena avec `scripts/aws_publish_curated.py --skip-upload`. Athena rend
  les mêmes totaux que le tableau ci-dessus : **241 921,12 USD** et **22 241,95 USD**.
- Durées Glue : 88 s et 61 s pour les jobs réussis ; 556 secondes-DPU au total, échecs
  compris, soit environ 0,07 USD au tarif de 0,44 USD par heure-DPU (tarif non vérifié
  pour `eu-north-1`).

Les identifiants de run diffèrent de ceux du poste local : ils dépendent du hachage du
code empaqueté. Les montants, eux, sont identiques.

## ML (stack `ml`) et Bedrock

| Étape | Résultat |
|---|---|
| Change Set `preview-09982137a3e4` sur `finops-autopilot-ml-dev` | 2 ressources (rôle d'exécution, groupe de modèles), `CREATE_COMPLETE` |
| Dépôt du run ML local `10c2cb55…96fd` sous `ml/predictions/runs/` | 11 fichiers, là où l'API les lit |
| Job d'entraînement SageMaker | **Non lancé** : aucun quota d'entraînement supérieur à 0 dans ce compte |
| Appel Converse avec outil, `eu.anthropic.claude-haiku-4-5-20251001-v1:0` | **Refusé** : `AccessDeniedException`, « Your account is currently being verified » |
| Même appel, profil `global.` du même modèle | **Refusé** : le formulaire de cas d'usage Anthropic n'a pas été soumis pour ce compte |
| Même appel, `eu.amazon.nova-lite-v1:0` | **Refusé** : `ThrottlingException`, « Too many tokens per day » |

Conséquences : la stack `ai` n'est pas déployée, et G05 reste sans appel réel réussi.
Autre point relevé : le profil `eu.` de Haiku 4.5 route vers six régions européennes, alors
que `ai.yaml` n'autorise qu'un ARN et que le compte est limité à `eu-north-1` par une
politique d'organisation. À traiter avant de déployer `ai`.

## Fondations (stack `foundation`) et budget

| Étape | Résultat |
|---|---|
| Premier Change Set sur `finops-autopilot-foundation-dev` | **Refusé** avant toute création : `Unrecognized resource types: [AWS::Budgets::Budget]` dans `eu-north-1` |
| Template corrigé (budget retiré), `py scripts/policy.py` | `"status": "PASS"` |
| Change Set `preview-0c6b32e912c2-wip` | 7 ressources (fournisseur OIDC GitHub, 3 rôles, 3 dépôts ECR), `CREATE_COMPLETE` |
| `aws budgets create-budget` : `finops-autopilot-dev-monthly` | 30 USD par mois sur tout le compte, crédits exclus, alertes e-mail à 50, 80 et 100 % du coût réel |

Le budget couvre le compte entier, sans filtre sur le tag `Project` : le compte ne sert
qu'à ce projet, et un filtre par tag ne compte rien tant que le tag n'est pas activé
comme tag d'allocation des coûts. Les rôles GitHub existent mais ne sont pas utilisés :
le déploiement se fait depuis le poste de travail (ADR-005).

## Ce que cela prouve, et ce que cela ne prouve pas

- Prouvé : les fichiers Parquet écrits par Spark (décimaux `decimal(38,12)`, dates,
  horodatages en microsecondes, partitions `year`/`month`) sont lus par Athena sans
  conversion, et les trois vues s'y créent telles quelles.
- Prouvé : l'ETL tourne sur Glue 6.0 avec les transformations partagées inchangées.
  Chaque job copie ses entrées sur son driver, lance le publieur local avec Spark en mode
  local, puis dépose le snapshot ; un snapshot déjà présent n'est jamais réécrit.
- Limite assumée : ce mode convient aux volumes de démonstration (quelques Mo). Il
  n'utilise pas les workers Glue pour le calcul.
- Non automatisé : l'enregistrement des tables dans Athena reste une étape manuelle après
  chaque run, pour que ce que sert l'application ne change pas sans décision.
- Non relevé : octets scannés par requête et coût réel dans la console de facturation.
- Non testé : l'API en mode Athena (`backend/app/services/athena.py`) contre ces tables.
