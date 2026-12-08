# ADR-015 — Décisions locales des batches B06 à B15

- **Statut : ACCEPTED** — révision 2 approuvée le 2026-12-08 par l'utilisateur,
  responsable de la revue technique. L'approbation porte sur les choix locaux tels que
  décrits ici, limites connues comprises ; elle ne lève aucune de ces limites.
- **Date :** 2026-12-08 — révision 2 approuvée ; **révision 3 du 2026-12-08** : correctifs
  de code des limites listées en révision 2, faits après l'approbation et **pas encore
  relus** (voir « Révision 3 » en fin de document)
- **Portée :** choix de développement local, réversibles. Aucun gate G03–G08 n'est
  approuvé par ce document ; les replis du plan (§3) restent en vigueur.

## Contexte

Les batches B06 à B10, B14 et B15 ont été réalisés localement en une session, sur les
données SYNTHETIC/DEMO du snapshot CURATED B05. B11 à B13 sont bloqués (aucun compte AWS)
et ne sont pas couverts. Plusieurs choix ont dû être faits pour avancer sans inventer de
décision AWS. Ils sont consignés ici pour revue.

## Décisions proposées

| # | Sujet | Choix local | Alternative écartée | Gate lié |
|---|---|---|---|---|
| 1 | Granularité ML | Une série par couple compte × service (6 séries de 365 jours). Aucune règle d'éligibilité ni repli automatique service/global n'est codé : à définir avant des données réelles | Série globale seule : masque les services ; par ressource : données absentes | G03 |
| 2 | Découpage | Les rôles B02 `train`/`validation`/`test` sont les splits chronologiques : 219 / 73 / 73 jours, soit environ 60/20/20 (écart assumé au « ~80/20 » du plan). Dans chaque split, 3 origines espacées de 21 jours pour un horizon de 30 jours : **les fenêtres se chevauchent de 9 jours** | Split 80/20 recalculé : aurait ignoré la séparation déjà scellée en B02 | G03 |
| 3 | Sélection | WAPE de validation le plus bas, **calculé sur l'ensemble des lignes des 3 fenêtres réunies** (pas une moyenne des WAPE par fenêtre) ; la baseline ne gagne qu'à égalité stricte, sans marge de tolérance ; test évalué une fois après le choix | Choisir sur le test : fuite méthodologique | — |
| 4 | Intervalles | Quantiles empiriques 10 %/90 % des résidus de validation du modèle retenu, par série, tous horizons confondus ; couverture mesurée en test sur ces bandes brutes | Intervalles Prophet seuls : non disponibles pour les autres modèles | — |
| 5 | Anomalies | Écart positif entre coût et prévision à un pas d'un **XGBoost global entraîné sur `train`** (ce n'est pas le modèle de prévision retenu), divisé par 1,4826 × MAD des résidus d'entraînement de la série ; seuil = meilleur F1 sur les labels de validation | Seuil fixé à la main ; détection des baisses (les crédits ne sont pas étiquetés anomalies) | — |
| 6 | Lecture « timeline » | L'application lit les trois rôles d'un même adaptateur comme une seule chronologie (`Scope.roles`), sous le libellé `timeline` | Fusion implicite par wildcard : interdite par le contrat B05 | — |
| 7 | Horloge de démonstration | `FINOPS_AS_OF=2025-12-10` : la prévision ne voit aucune observation postérieure ; les écrans s'arrêtent à cette date. C'est une horloge d'affichage, pas un contrôle d'accès : l'API accepte une date postérieure | « Aujourd'hui » réel : les données DEMO s'arrêtent fin 2025 | — |
| 8 | Budgets | Fichier versionné `data/analytics/budgets.demo.json`, 21 000 USD/mois, périmètre global, explicitement DEMO | Valeur codée dans l'application : interdit par le plan | G07 |
| 9 | Authentification | Jetons porteurs (fichier hors dépôt ou secret injecté). **`required` est le défaut** ; `local-demo` (sans jeton) doit être demandé explicitement et l'API refuse de démarrer avec ce mode hors `FINOPS_MODE=local` | OIDC/IdP : dépend de la topologie cloud | G06 |
| 10 | Grafana local | Plugin Infinity vers l'API FastAPI : Grafana n'implémente aucune formule | Athena en local : dépendance cloud silencieuse | G06 |
| 11 | SQL généré | Validation SQLGlot (dialecte Athena) puis réécriture : chaque table est lue à travers une sous-requête qui n'expose que les colonnes autorisées et porte provenance, comptes autorisés et période littérale. Reste ouvert pour G05 : aucune exécution sur Athena | Confiance dans l'IAM ou le prompt seuls | G05 |
| 12 | Réseau cible | **Retiré de cet ADR.** Ce n'est pas un choix local : la proposition et la comparaison de coûts sont dans [ADR-007](ADR-007-topologie-ecs-securite.md) | — | G04, G06 |
| 13 | Outils de politique | Image locale contenant cfn-lint 1.62.0, cfn-guard 3.4.0 et OPA 1.23.0, **épinglés par version ; cfn-guard et OPA aussi par SHA-256** | Installation sur le poste : non reproductible sous Windows | — |
| 14 | Périmètre de l'agent | **Dry-run uniquement.** Une seule modification autorisée : une réduction du paramètre `InstanceSize` de la stack de démonstration ; l'approbation est lue dans un registre séparé et tout est revérifié à l'exécution ; noms d'approbateurs fictifs ; aucun client GitHub ou CloudFormation réel | YAML libre produit par un LLM : interdit par le plan | G08 |
| 15 | Hypothèses tarifaires | Fichier `agent/pricing/demo_price_assumptions.json`, valeurs illustratives étiquetées, tailles abstraites | Prix AWS réels : non vérifiés, donc non revendiqués | — |

## Impacts

- Les métriques ML et les montants affichés ne valent que pour les données synthétiques.
- Changer le périmètre (compte, service, rôles) crée un nouveau run ; rien n'est écrasé.
- Les points 9, 11 et 14 et l'ADR-007 doivent être tranchés avant toute exposition ou
  tout déploiement.

## Limites connues

### Évaluation ML (points 2 à 5)

- Les 521 couples évalués en test sont des lignes de fenêtres (6 séries × 30 jours × 3
  fenêtres = 540, moins 19 coûts inconnus), pas des jours distincts : les jours des zones
  de chevauchement comptent deux fois.
- L'écart qui décide du modèle est faible : 14,37 % contre 14,57 % de WAPE en validation,
  sur trois fenêtres qui se chevauchent. Il n'est pas démontré significatif.
- Les bandes publiées dans `ml_forecast` sont élargies au besoin pour contenir la
  prévision ; la couverture de 79,3 % a été mesurée sur les bandes brutes, pas sur
  celles-ci. La bande agrégée servie par l'API est une somme de bandes par série : une
  enveloppe, pas un intervalle calibré.
- Le coût « attendu » d'une anomalie vient de XGBoost, le moins bon des cinq modèles en
  validation à 30 jours, et non de la baseline retenue pour la prévision.
- L'échelle MAD est calculée sur des résidus d'entraînement (dans l'échantillon), donc
  sous-estimée : le seuil calibré vaut 14,87 et ne se lit pas comme un écart-type robuste.
- Le seuil exige des labels. Des données réelles n'en ont pas : la règle de seuil pour ce
  cas n'est pas définie.
- La baseline saisonnière recopie telle quelle la valeur du même jour de la semaine
  précédente, y compris un crédit négatif isolé (visible sur la figure de test).

### Authentification (point 9)

- Corrigé en révision 3 : le frontend demande un jeton quand l'API répond 401 et le garde
  en mémoire seulement ; la datasource Grafana envoie un jeton fourni par variable
  d'environnement ; `/docs` et `/openapi.json` ne sont plus servis en mode `required`.
- Reste ouvert : jetons statiques en clair, sans expiration, rotation ni limitation de
  débit. Le choix entre jetons et OIDC sur l'ALB relève toujours de G06.
- Un utilisateur Grafana voit ce que voit le jeton de Grafana, pas ses propres comptes.

### Validateur SQL (point 11)

Corrigé en révision 3, avec tests :

- **Période.** Bornes littérales basse et haute exigées dans les termes `AND` de premier
  niveau du `WHERE`, 366 jours au plus. Elles sont recopiées dans la lecture de chaque
  table : la période ne dépend plus de ce que le modèle écrit ailleurs dans la requête.
- **Jointures.** Trois tables au plus ; toute jointure doit avoir une égalité entre deux
  colonnes ; produit cartésien refusé. Une requête générée est interrompue après 10 secondes.
- **Colonnes.** Chaque table est lue par une liste explicite de colonnes autorisées :
  `SELECT *` et les alias ne peuvent plus atteindre une colonne hors liste.
- **Étiquetage.** Un alias ne peut plus renommer une valeur en `account_id`, `data_source`,
  `adapter`, `role`, `currency` ou `cost_basis`.
- Le dialecte de sortie est un paramètre (`duckdb` en local, `athena` possible).

Reste ouvert, **bloquant pour G05** : aucune requête n'a été exécutée sur Athena ; le SQL
Athena produit est seulement relu par l'analyseur. La condition de jointure peut encore
être peu sélective (égalité sur la date) : le garde-fou est alors le délai de 10 secondes.

### Agent (point 14)

Corrigé en révision 3, avec tests :

- `execute` ne reçoit plus d'approbation de son appelant : elle est lue dans un registre
  séparé (`ApprovalClient`). La porte de proposition est réévaluée avec la politique
  courante et le Change Set est relu avant exécution.
- Le constat et l'entrée d'inventaire doivent désigner la même ressource et la même
  stack ; l'identifiant logique attendu vient de `stack_resources` dans `policy.json`.
- Seule une réduction de taille passe (`not_a_downsize`, en Python et en Rego).
- Les contrôles de templates (cfn-lint, cfn-guard, OPA) sont appelés avant d'ouvrir une PR.

Reste **requis avant G08** :

- Le registre d'approbation n'existe que comme double de test. L'identité réelle de
  l'approbateur dépend du client à écrire (relecteurs d'un environnement GitHub protégé).
- `policy.json` n'est protégé par aucun CODEOWNERS.
- OPA n'est pas dans le chemin d'exécution : la porte Python décide, Rego est comparé sur
  36 cas. Cela ne prouve pas l'équivalence des deux.
- Les workflows `preview-infra` et `deploy-manual` ne savent pas traiter la stack de
  démonstration (nom, format du fichier de paramètres, motif du rôle).

### Outils (point 13)

- cfn-lint et PyYAML sont épinglés par version, pas par empreinte. Les règles Guard ne
  refusent que `Action: "*"` exact et ne voient pas un CIDR passé par `!Ref`
  (le motif du paramètre `AllowedIngressCidr` refuse désormais tout `0.0.0.0/n`).

### Autres

- `Scope.roles` et `Scope.accounts` ont été ajoutés à la couche KPI B05 ; les tests
  B05 n'ont pas été modifiés et passent toujours.
- La valeur de 21 000 USD du budget de démonstration n'a pas de justification documentée.

## Preuves

[B06](../evidence/B06.md), [B07](../evidence/B07.md), [B08](../evidence/B08.md),
[B10](../evidence/B10.md), [B14](../evidence/B14.md), [B15](../evidence/B15.md).
Ces rapports décrivent l'état avant la révision 2. Révisions 2 et 3 :
[preuve](../evidence/ADR-015-revisions.md).

## Révision 2 (2026-12-08)

Demandée par la revue technique, puis approuvée le 2026-12-08. Les gates G03 à G08 et
l'ADR-007 restent PROPOSED.

| Point | Changement |
|---|---|
| 2 à 5 | Descriptions alignées sur le code : chevauchement des fenêtres, WAPE sur lignes réunies, modèle des anomalies |
| 9 | Code : défaut `required`, `local-demo` refusé hors mode local, lecture de `FINOPS_API_TOKENS_JSON` ; 4 tests ajoutés. Frontend et Grafana : limites consignées, renvoyées à G06 |
| 11 | Limites consignées comme bloquantes pour G05 ; aucun correctif de code |
| 12 | Déplacé dans ADR-007 avec comparaison de coûts |
| 13 | Code : versions et empreintes épinglées dans `infrastructure/tools.Dockerfile` |
| 14 | Périmètre « dry-run » explicite ; prérequis G08 consignés ; aucun correctif de code |

## Révision 3 (2026-12-08)

Correctifs de code faits après l'approbation de la révision 2, à la demande de
l'utilisateur (« tout terminer sauf le déploiement »). **Non relus par un tiers.**

| Point | Changement |
|---|---|
| 9 | Jeton côté frontend (mémoire seule) et Grafana ; documentation interactive fermée en `required` ; mode hébergé `aws-demo` reconnu par `/health/ready` |
| 11 | Période littérale bornée, limites de jointures, colonnes par liste explicite, délai de 10 s, dialecte de sortie paramétrable |
| 14 | Approbation hors appelant, revalidation à l'exécution, liaison ressource–stack, réduction seulement, contrôles de templates avant PR |
| ADR-007 | `nginx` et Grafana configurables pour une tâche Fargate ; fournisseur Bedrock câblé ; règle Guard sur les services ECS |
