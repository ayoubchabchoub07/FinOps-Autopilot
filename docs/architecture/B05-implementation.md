# B05 — Plan et journal CLEAN → CURATED

Date : 2026-11-28. Autorisation : B05 sur nouvelle branche.
Base : `ff45e77`, branche `batch/b05-curated-kpis`, dépôt initial propre.
Spécification : plan directeur §5 et B05 ; ADR existantes conservées.

## Décisions d'exécution

- Exécution du périmètre déjà validé, tests d'abord, aucune opération AWS.
- Branche dans le checkout courant conformément à la demande ; pas de worktree supplémentaire.
- Conserver les snapshots immuables B04 : chaque publication B05 consomme un
  snapshot CLEAN complet vérifié et recalcule toutes ses périodes. Ce choix local
  coûte plus de calcul qu'un delta mais évite de perdre les périodes inchangées.
- Préserver source, adaptateur et rôle (train/validation/test/fixture), devise et
  base dans les agrégats et filtres, pour éviter les mélanges et fuites entre splits.
- Utilisation d'un seul snapshot par catalogue ; contrôle des hashes et marqueur.
- Coûts exacts Decimal(38,12), null distinct de zéro, aucune imputation des jours absents.
- Budgets explicites par fichier avec provenance/base supplémentaires ; formules
  ML prêtes à recevoir des sorties, aucun entraînement ni prédiction fabriquée.
- K8s : moyennes des échantillons, ratio des sommes uniquement sur métriques
  complètes ; aucune affirmation de pondération temporelle sans durée de mesure.
- Le catalogue exporte un mapping Glue/Athena, sans création de ressources cloud.

## Séquence

1. Tests de fixtures manuelles et transformations Spark des cinq tables.
2. Publication Parquet, réconciliation, rejeu et contrôle d'intégrité.
3. Catalogue DuckDB, vues SQL, budgets et fonctions KPI communes.
4. Exécution sur CLEAN B04, non-régression, revue indépendante, docs et preuves.

Pre-flight : CLEAN B04 porte `adapter`, `role`, `business_key`, types Spark et
lineage ; les montants absents restent null. Les contrats budgets B03 n'ont pas
de base/source de données : extension locale explicite, sans changer B03.

## Journal

- Baseline hôte : 69 PASS, 12 SKIP Spark, 15 sous-tests PASS.
- Docker Desktop démarré pour les tests locaux ; accès au moteur hors sandbox requis.
- Tests initiaux en échec avant implémentation : quatre transformations, deux
  scénarios de publication et six KPI. Première suite de transformations : 4 PASS.
- Première intégration : code modifié dans un bind mount pendant le test de
  rejeu, empreinte différente attendue ; passage à une image figée pour vérifier.
- Revue indépendante : quatre points importants corrigés avec régressions
  RED→GREEN (SQL archivé, mois vide, cutoff MTD, budgets Parquet typés).
- Ruling : conserver le refus des runs incomplets, conforme à ADR-013 ; reprise
  vers une nouvelle racine, sans nettoyage implicite. Coût : intervention locale
  après interruption ou collision de lancements, documentée dans le runbook.
- Ruling : classer la validation stricte des configurations budgets et les sommes
  manuelles par dimension comme exigences de qualité B05 ; ajout des contrôles et
  tests. Coût : rejet des configurations auparavant silencieusement acceptées.
- Revue mineure différée : top services ne filtre pas encore un compte ; le grain
  le permet mais l'API B05 expose seulement global/service. Pas de chiffre erroné,
  refus explicite et limite documentée. Le futur besoin dashboard relève de B07.
- L'intégration Spark a révélé `pytz` manquant lors de la conversion DuckDB des
  timestamps UTC ; dépendance verrouillée, test réel ensuite vert.
- Exécution réelle B04 → B05 puis DuckDB Windows : chemins de CRC de 261 caractères
  non lisibles sans préfixe Windows étendu. Deux régressions observées puis corrigées :
  inventaire de fichiers et lecture DuckDB des chemins longs natifs. Aucun réglage
  global Windows modifié. Suite et démonstration réexécutées après correction.
- Les modèles, déploiements cloud et API métier restent hors périmètre autorisé ;
  les contrats scalaires de forecast/anomalies/économies sont documentés.
- Final : 94 tests data PASS, 15 sous-tests PASS et 1 SKIP Windows dans Docker ;
  86 tests hôte PASS, 15 sous-tests PASS et 17 SKIP Spark ; 4 tests React PASS.
  Lint, format, TypeScript et build PASS. Démonstration sur les 2 195 lignes CLEAN,
  réconciliation indépendante et rejeu final validés ; voir le rapport B05.
