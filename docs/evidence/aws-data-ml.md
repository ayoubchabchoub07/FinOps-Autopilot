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

## Ce que cela prouve, et ce que cela ne prouve pas

- Prouvé : les fichiers Parquet écrits par Spark en local (décimaux `decimal(38,12)`,
  dates, horodatages en microsecondes, partitions `year`/`month`) sont lus par Athena sans
  conversion, et les trois vues s'y créent telles quelles.
- **Non prouvé : l'ETL sur Glue.** Le snapshot CURATED a été calculé en local puis déposé.
  Les scripts Glue ne sont pas écrits. Écart relevé : le code local tourne sur
  PySpark 4.1.1 et Python 3.13, alors que le template `pipeline` demande Glue 5.0.
- Non relevé : octets scannés par requête et coût réel dans la console de facturation.
- Non testé : l'API en mode Athena (`backend/app/services/athena.py`) contre ces tables.
