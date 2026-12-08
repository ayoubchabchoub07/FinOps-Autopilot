# ADR-015 — preuves des révisions 2 et 3

Date : 8 décembre 2026. Tout est local ; **aucun appel AWS, aucune ressource créée**.
Révision 2 : approuvée par l'utilisateur. Révision 3 : correctifs faits ensuite, non relus.

## Commandes exécutées et résultats observés

| Commande | Résultat |
|---|---|
| `.venv/Scripts/python.exe -m pytest -q` | 290 PASS, 17 ignorés (tests Spark, lancés par `scripts/etl.py test`, non relancés ici) |
| `npm.cmd run test -- --run` (frontend) | 7 PASS ; `typecheck`, `lint`, `prettier --check`, `build` : PASS |
| `ruff check` et `ruff format --check` sur `backend scripts data ml agent` | PASS |
| `python scripts/policy.py` | PASS : cfn-lint 7/7, cfn-guard 7/7, 10 cas négatifs, 36 cas OPA ; cfn-lint 1.62.0, cfn-guard 3.4.0, OPA 1.23.0 |
| `python scripts/tasks.py dev` puis `smoke` | 3 conteneurs sains ; smoke PASS |
| `python scripts/acceptance.py` | 20 contrôles PASS sur les images reconstruites (dépendance `boto3` incluse) |

## Mode `required` vérifié sur la stack locale

Stack relancée avec `FINOPS_AUTH_MODE=required`, un jeton injecté par
`FINOPS_API_TOKENS_JSON` et le même jeton donné à Grafana, puis remise en `local-demo`.

| Appel | Attendu | Observé |
|---|---|---|
| `GET /api/meta` sans jeton | 401 | 401 |
| `GET /api/meta` avec jeton | 200 | 200 |
| `GET /api/docs` sans jeton | 404 | 404 |
| `GET /api/health/live` | 200 | 200 |
| Requête de la datasource Grafana vers `/kpis/overview` | données | 200, 1 série, sans erreur |

## Ce que couvrent les nouveaux tests

- **Authentification** (5 tests) : défaut `required` ; `local-demo` refusé hors mode
  local ; jetons lus depuis un secret injecté ; documentation fermée ; fournisseur
  Bedrock construit seulement en configuration hébergée valide.
- **Validateur SQL** (9 cas d'attaque ajoutés, 29 au total, et 4 tests) : période
  tautologique, sans borne haute, sous un `OR`, trop longue ; produit cartésien, jointure
  sans clé ; alias d'identité ; `SELECT *` limité aux colonnes autorisées ; période
  recopiée sur chaque table jointe ; interruption d'une requête trop longue.
- **Agent** (71 tests, 36 cas partagés Python/Rego) : approbation absente du registre ;
  proposition modifiée en mémoire ; Change Set modifié après prévisualisation ; politique
  retirée depuis la proposition ; ressource ou identifiant logique non concordants ;
  augmentation de taille ; contrôles de templates en échec.
- **Frontend** (1 test) : sur un 401, saisie du jeton, envoi en en-tête `Bearer`, rien
  dans `localStorage` ni `sessionStorage`.

## Accès hébergé testé sur doubles (aucun service AWS appelé)

`backend/tests/test_athena.py`, 20 tests : un faux client Athena exécute chaque requête
sur le snapshot local après l'avoir retraduite depuis le dialecte Athena, et répond au
format du service (chaînes, ligne d'en-tête, pages). Pour 8 appels d'API et deux
utilisateurs (tous comptes, restreint à `acct-a`), la réponse par ce chemin est
**identique** à celle du magasin local. Vérifié aussi : valeurs passées en paramètres
d'exécution et non insérées dans le SQL, résultats ML lus sous `ml/predictions/runs/`,
requête en échec, annulée ou trop longue, refus du mode Athena en local.
Cela prouve la tuyauterie et la traduction SQL, pas le comportement du vrai service.

Point d'entrée SageMaker (`ml/training/train.py`) : 1 test de correspondance des chemins.

## Image d'entraînement exécutée en local comme le ferait SageMaker

`docker build -f ml/training/Dockerfile -t finops-ml-training:local .` : image de 1,59 Go.
Lancée avec `docker run --network none ... train`, le snapshot CURATED et les labels
montés en lecture seule sous `/opt/ml/input/data/`, les hyperparamètres dans
`/opt/ml/input/config/hyperparameters.json`. Aucun service AWS appelé.

| Contrôle | Résultat |
|---|---|
| Code de sortie | 0 |
| Identifiant du run | `10c2cb55…b596fd`, identique au run local |
| Modèle retenu, couverture des intervalles | identiques au run local |
| 180 prévisions (`ml_forecast.json`) | identiques, hors horodatage |
| Métriques d'anomalies | identiques |
| WAPE des trois baselines et de XGBoost | identiques |
| WAPE de Prophet | **différent** : validation 14,555 % contre 14,569 % ; test 11,535 % contre 11,552 % |

Prophet ne donne donc pas exactement le même résultat sous Linux (conteneur) et sous
Windows (poste). L'écart, 0,014 point, est dix fois plus petit que la marge qui décide du
modèle (0,2 point) et ne change pas le choix. Conséquence : le rejeu « octet pour octet »
de B06 vaut sur une même plateforme, pas entre plateformes, alors que l'identifiant du
run est le même.

## Empreintes des outils

OPA 1.23.0 : l'empreinte épinglée est celle que publie le projet pour cette version ; le
binaire de GitHub et celui de l'image qui a produit les preuves B10 ont la même.
cfn-guard 3.4.0 : empreinte de l'archive de la version, binaire identique à celui de B10.

## Non fait

- Points d'entrée Glue : les orchestrateurs `data/etl` lisent et écrivent sur disque
  local (chemins, empreintes de fichiers). Les faire tourner sur Glue demande de revoir
  cette couche d'accès et de l'essayer sur le service ; pas un simple enrobage.
- Datasource Athena de Grafana (Grafana passe par l'API, qui applique formules et filtres).
- Clients GitHub et CloudFormation réels de l'agent.
- Le rôle de service CloudFormation est écrit (lint et Guard PASS) mais jamais essayé.
- Améliorations ML de `NEXT-STEPS` partie 6 (baseline médiane, jeu d'anomalies plus dur) :
  elles changeraient le run ML et toutes les valeurs des preuves B06 à B09.
- Test de bout en bout dans un navigateur ; audit d'accessibilité.
- Les coûts de l'ADR-007 ne sont pas vérifiés.
