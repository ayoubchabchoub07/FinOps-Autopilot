# B09 — Validation locale de la plateforme principale

```text
BATCH: B09 - Test d'intégration locale de la plateforme principale
STATUS: PASS (local) - note à relire par l'équipe avant toute étape AWS
CHANGES: scripts/pipeline.py, scripts/acceptance.py, scripts/tasks.py (pipeline, acceptance), docs
TESTS: pipeline de bout en bout PASS ; 20 contrôles sur la stack démarrée PASS ; rejeu : mêmes identifiants et mêmes totaux
DELIVERABLES: une commande pour tout le pipeline, une commande de validation, 3 scénarios de démonstration
DECISIONS: aucune nouvelle ; ADR-015
RISKS: pas de test depuis un clone vierge sur une autre machine ; revue humaine non faite
NEXT: B10 (préparation, sans déploiement)
```

Date : 8 décembre 2026. Données **SYNTHETIC/DEMO** uniquement. Aucun service AWS utilisé.

## Chaîne exécutée

`python scripts/pipeline.py` enchaîne : génération synthétique → ingestion RAW (7 objets)
→ CLEAN (Spark) → CURATED (Spark, avec budgets de démonstration) → run ML → recalcul
indépendant des métriques → agent en dry-run → écriture des identifiants dans `.env`.

| Étape | Identifiant obtenu |
|---|---|
| CLEAN | `a08bfed3e20b29f1626ca73dc2c19cf7f7fa8416d699c55dfd7d7335dfaa09d4` |
| CURATED | `2cab042aad1a41a82698adc7546626528b4e7fcd7a9b4ec8b1541afb448b8283` |
| ML | `10c2cb552bdee57f86773b8e3290704a22a32eca36a76c3ef41a4d5719b596fd` |

Rejouer la commande redonne les mêmes trois identifiants : chaque étape vérifie puis
réutilise son résultat, rien n'est additionné.

## Contrôles sur la stack démarrée

`python scripts/acceptance.py` recalcule les montants de référence **directement sur les
fichiers Parquet**, avec son propre SQL, puis les compare à ce que l'application sert à
travers nginx. Résultat : [20 contrôles, tous PASS](B09-acceptance.json).

| Référence Parquet | Valeur |
|---|---:|
| Total de l'année (2 190 lignes) | 241 921,12 USD |
| Novembre 2025 | 22 241,95 USD |
| Décembre au 10 (MTD) | 8 278,96 USD |

Contrôles : MTD, total de période, effet du filtre service, classement des services,
fin de mois = MTD + jours restants, KPI 30 jours distinct, 30 dates par série, nombre
d'anomalies ouvertes, allocation OpenCost non ajoutée à la facture, étiquette DEMO et
identifiants de snapshot, fraîcheur du pipeline, refus d'une demande destructive, pas de
chiffre inventé sur une période vide, dashboard Grafana fermé aux anonymes et renvoyant
les mêmes totaux par service.

## Trois scénarios de démonstration

1. **Hausse de coût par service.** Juin 18 420,17 → juillet 23 706,17 USD. La hausse se
   décompose exactement : EC2 +3 081,02, RDS +1 462,89, S3 +742,09. C'est une
   décomposition, pas une analyse de cause (le générateur applique un changement de
   régime au jour 180).
2. **Dépassement budgétaire prévu.** Au 10 décembre : réalisé 8 278,96, fin de mois prévue
   25 538,14, budget de démonstration 21 000 → dépassement prévu de 4 538,14 USD.
   L'assistant donne les mêmes trois chiffres, tirés de l'outil `get_forecast`.
3. **Anomalie expliquée.** 14 août 2025, `demo-account-b` / EC2 : 704,90 USD observés
   contre 274,16 attendus (+157 %), sévérité élevée, détecteur par résidus, seuil et
   version du modèle joints à l'événement.

## Revue qualité

| Point | Constat |
|---|---|
| Tests | 244 PASS et 17 SKIP sur l'hôte (tests Spark, couverts par le conteneur : 94 PASS, 1 SKIP) ; 6 tests React PASS |
| Lint, format, typage, build | PASS |
| Dépendances | verrouillées (`uv.lock`, `requirements.lock`, `package-lock.json`) |
| Journaux | événements JSON ; ni question, ni prompt, ni jeton dans les logs de chat |
| Absence de données | API 503 explicite, écrans sans chiffre, assistant `insufficient_data` |
| Secrets | aucun dans le dépôt ; mot de passe Grafana et jetons hors Git |
| Accessibilité | repères `nav`/`main`, libellés de formulaires, focus visible, statuts annoncés ; pas d'audit outillé |

## Non vérifié

- La procédure n'a pas été rejouée depuis un clone vierge sur une autre machine.
- Le déclenchement de la CI sur une vraie pull request reste non observé (B01 PARTIAL).
- Cette note n'est ni signée ni relue par un tiers : elle doit l'être avant AWS.
