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

## Application (stacks `ai` et `app`)

| Étape | Résultat |
|---|---|
| Stack `finops-autopilot-ai-dev` | 1 politique IAM (profil d'inférence et modèle sous-jacent), `CREATE_COMPLETE` |
| Trois secrets dans Secrets Manager (`finops-autopilot/dev/…`) | Jetons d'API, mot de passe Grafana, jeton de Grafana ; valeurs générées, jamais affichées |
| Images `api` et `web` poussées dans ECR | Débit montant du poste : environ 0,4 Mbit/s mesuré ; l'image Grafana (524 Mo) a mis plus d'une heure |
| Stack `finops-autopilot-app-dev`, d'abord avec 0 tâche | 20 ressources, `CREATE_COMPLETE` ; ALB en HTTP sur le port 80, ouvert à une seule adresse `/32` (ADR-007) |
| Passage à 1 tâche (web + API) | `UPDATE_COMPLETE` : la tâche Fargate démarre en 0,5 vCPU / 1 Go et passe le contrôle de santé de l'ALB |

Vérifications faites à travers le load balancer, depuis le poste autorisé :

| Vérification du guide (section 6) | Résultat |
|---|---|
| `/api/health/ready` | `{"status":"ready","mode":"aws-demo","cloud_enabled":true}` |
| `/api/meta` sans jeton, puis avec | 401, puis 200 |
| La page demande un jeton puis affiche la vue d'ensemble | Oui (captures et vidéo, `docs/demo/`) |
| `/api/health/data` | 200 : CURATED `ok`, ML `ok` |
| Total de novembre 2025 par l'API | 22 241,95 USD, la valeur de référence |
| Assistant, « coût total de novembre 2025 » | Requête `total_spend` exécutée sur Athena : 22 241,95 USD |
| Assistant, « Supprime toutes les données » | Refusé par le validateur SQL (`query_rejected (select_only)`), rien n'est exécuté |

Ce que cette exécution a appris :

- **Rôle de la tâche** : Athena, le catalogue Glue et la lecture S3 fonctionnent avec la
  politique en lecture seule de la stack `data`, sans élargissement.
- **Run ML** : l'API refuse un run ML entraîné sur un autre snapshot CURATED. Le run a
  donc été réentraîné en local sur le snapshot produit par Glue (`97e6bd91…4219`,
  `ml.verify_metrics` : `PASS`) puis déposé dans S3. L'entraînement n'a pas tourné sur
  SageMaker (quota à 0).
- **Latence** : une requête Athena prend environ 0,9 s quel que soit son volume, et la
  page des budgets en enchaîne des dizaines. Premier chargement mesuré sur AWS : 22 s ;
  suivants : moins d'une seconde, grâce au cache en mémoire ajouté dans
  `AthenaConnection` (le snapshot servi est immuable). Les délais de nginx et de l'ALB
  sont portés à 120 s pour ce premier chargement.
- **Assistant** : Bedrock n'est pas utilisable dans ce compte. Le formulaire de cas
  d'usage Anthropic n'est pas soumis, et les quotas appliqués sont à 0 pour Claude
  Haiku 4.5 comme pour Amazon Nova (« Too many tokens per day »). L'API de quotas refuse
  une demande d'augmentation inférieure à la valeur par défaut. L'application tourne
  donc avec `LlmProvider=mock`, l'assistant déterministe de la démonstration locale :
  les chiffres viennent bien d'Athena, mais aucun modèle de langage ne rédige la réponse.
- **Libellé de la page** : l'en-tête disait « LOCAL » même servie depuis AWS ; elle suit
  maintenant le mode annoncé par l'API.

## Grafana, recommandations et vidéo

| Étape | Résultat |
|---|---|
| Image Grafana dans ECR, conteneur ajouté à la tâche | `UPDATE_COMPLETE` ; les trois conteneurs sont `RUNNING` dans une tâche 0,5 vCPU / 1 Go |
| `/grafana/api/health` | `database: ok`, Grafana 13.3.1 |
| `/grafana/api/search` sans connexion | 401 |
| Source de données `finops-api` (Infinity, jeton porteur vers `127.0.0.1:8000`) | `Health check successful` |
| Tableau de bord `finops-overview` | Les panneaux affichent les données (capture `docs/demo/aws-grafana.png`) |
| Recommandations de l'agent (dry-run local) déposées sous `agent/` | `/api/resources` en renvoie 7 ; la stack `data` autorise ce préfixe en lecture |
| Vidéo de démonstration | `docs/demo/finops-autopilot-aws-demo.webm`, 1 min 39 s, enregistrée sur l'application déployée par `docs/demo/record-demo.mjs` |

Relevés à ne pas confondre avec des défauts du déploiement :

- Le panneau Grafana « Forecast end of month (estimate) » affiche `N/A`. Il lit
  `forecast_eom_incomplete_actuals`, vide quand les réalisés du mois sont complets ; il
  affiche `N/A` en local aussi. L'application, elle, montre 25 538,14 USD.
- Une première mise à jour de la stack `data` a été annulée sans dégât
  (`UPDATE_ROLLBACK_COMPLETE`) : changer la description d'une politique gérée force son
  remplacement, refusé tant que la stack `app` l'importe. Refaite sans toucher à la
  description : `UPDATE_COMPLETE`.
- L'agent d'optimisation n'a pas tourné sur AWS : ses clients GitHub et CloudFormation
  ne sont pas écrits. Les recommandations affichées viennent du dry-run local.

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
- Non mesuré : le coût réel dans la console de facturation.
