# ADR-015 — Décisions locales des batches B06 à B15

- **Statut : PROPOSED** (aucun approbateur désigné ; à valider par l'équipe)
- **Date :** 2026-12-08
- **Portée :** choix de développement local, réversibles. Aucun gate G03–G08 n'est
  approuvé par ce document ; les replis du plan (§3) restent en vigueur.

## Contexte

Les batches B06 à B10, B14 et B15 ont été réalisés localement en une session, sur les
données SYNTHETIC/DEMO du snapshot CURATED B05. Plusieurs choix ont dû être faits pour
avancer sans inventer de décision AWS. Ils sont consignés ici pour revue.

## Décisions proposées

| # | Sujet | Choix local | Alternative écartée | Gate lié |
|---|---|---|---|---|
| 1 | Granularité ML | Une série par couple compte × service (6 séries de 365 jours) | Série globale seule : masque les services ; par ressource : données absentes | G03 |
| 2 | Découpage | Les rôles B02 `train`/`validation`/`test` sont les splits chronologiques ; sélection du modèle sur validation uniquement, test évalué une fois | Split 80/20 recalculé : aurait ignoré la séparation déjà scellée en B02 | G03 |
| 3 | Sélection | WAPE moyen le plus bas sur 3 fenêtres glissantes de 30 jours ; à égalité la baseline gagne | Choisir sur le test : fuite méthodologique | — |
| 4 | Intervalles | Quantiles empiriques 10 %/90 % des résidus de validation, par série ; couverture mesurée en test | Intervalles Prophet seuls : non disponibles pour les autres modèles | — |
| 5 | Anomalies | Écart positif entre coût et prévision à un pas (modèle entraîné sur `train`), normalisé par MAD ; seuil calibré sur les labels de validation | Seuil fixé à la main ; détection des baisses (les crédits ne sont pas étiquetés anomalies) | — |
| 6 | Lecture « timeline » | L'application lit les trois rôles d'un même adaptateur comme une seule chronologie (`Scope.roles`), sous le libellé `timeline` | Fusion implicite par wildcard : interdite par le contrat B05 | — |
| 7 | Horloge de démonstration | `FINOPS_AS_OF=2025-12-10` : la prévision ne voit aucune observation postérieure ; les écrans s'arrêtent à cette date | « Aujourd'hui » réel : les données DEMO s'arrêtent fin 2025 | — |
| 8 | Budgets | Fichier versionné `data/analytics/budgets.demo.json`, 21 000 USD/mois, périmètre global, explicitement DEMO | Valeur codée dans l'application : interdit par le plan | G07 |
| 9 | Authentification | Jetons porteurs dans un fichier hors dépôt ; mode `local-demo` sans jeton réservé au poste local ; `required` obligatoire avant tout hébergement | OIDC/IdP : dépend de la topologie cloud | G06 |
| 10 | Grafana local | Plugin Infinity vers l'API FastAPI : Grafana n'implémente aucune formule | Athena en local : dépendance cloud silencieuse | G06 |
| 11 | SQL généré | Validation SQLGlot (dialecte Athena) puis réécriture : chaque table est lue à travers un filtre provenance + comptes autorisés | Confiance dans l'IAM ou le prompt seuls | G05 |
| 12 | Réseau cible | Sous-réseaux publics sans NAT, tâches Fargate joignables uniquement depuis l'ALB HTTPS | NAT Gateway : coût fixe ; endpoints VPC : à chiffrer | G04, G06 |
| 13 | Outils de politique | Image locale contenant cfn-lint, cfn-guard et OPA (versions relevées dans les preuves) | Installation sur le poste : non reproductible sous Windows | — |
| 14 | Périmètre de l'agent | Une seule modification autorisée : le paramètre `InstanceSize` de la stack de démonstration ; noms d'approbateurs fictifs | YAML libre produit par un LLM : interdit par le plan | G08 |
| 15 | Hypothèses tarifaires | Fichier `agent/pricing/demo_price_assumptions.json`, valeurs illustratives étiquetées, tailles abstraites | Prix AWS réels : non vérifiés, donc non revendiqués | — |

## Impacts

- Les métriques ML et les montants affichés ne valent que pour les données synthétiques.
- Changer le périmètre (compte, service, rôles) crée un nouveau run ; rien n'est écrasé.
- Les points 9, 12 et 14 doivent être tranchés avant toute exposition ou tout déploiement.

## Limites connues

- La baseline saisonnière recopie telle quelle la valeur du même jour de la semaine
  précédente, y compris un crédit négatif isolé (visible sur la figure de test).
- Les versions de cfn-guard et d'OPA sont prises à la dernière publication lors de la
  construction de l'image ; elles sont relevées mais pas épinglées par empreinte.
- `Scope.roles` et `Scope.accounts` ont été ajoutés à la couche KPI B05 ; les tests
  B05 n'ont pas été modifiés et passent toujours.

## Preuves

[B06](../evidence/B06.md), [B07](../evidence/B07.md), [B08](../evidence/B08.md),
[B10](../evidence/B10.md), [B14](../evidence/B14.md), [B15](../evidence/B15.md).
