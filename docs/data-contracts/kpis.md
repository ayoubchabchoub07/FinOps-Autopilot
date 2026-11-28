# CURATED v1 — dimensions, SQL et KPI

Date : 2026-11-28. Toutes les démonstrations B05 sont **SYNTHETIC/DEMO**.
Les formules communes vivent dans `data/analytics/kpis.py`, les requêtes dans
`data/analytics/sql/`. Aucun dashboard ne doit réimplémenter ces calculs.

## Tables et grain

`SCOPE` signifie toujours `data_source + adapter + role + currency + cost_basis`.
Un catalogue charge **un seul run** vérifié, jamais le glob de plusieurs snapshots.

| Table | Clé de regroupement en plus de SCOPE | Mesures |
|---|---|---|
| daily_cost_by_service | usage_date, account_id, region, service_name | somme cost_amount, record_count, observed_count, missing_count |
| daily_cost_by_account | usage_date, account_id, region | mêmes mesures |
| daily_cost_by_team | usage_date, account_id, region, team nullable | mêmes mesures |
| daily_k8s_usage | usage_date, cluster_id, namespace, workload, container | somme allocated_cost_amount, moyennes CPU/mémoire, comptes d'échantillons, ratio CPU |
| resource_inventory_snapshot | snapshot_date, source, adapter, role, account, region, type, resource | dernière observation UTC du jour, historique des jours conservé |
| finops_budgets | période mensuelle, SCOPE, scope_type, scope_id, effective_at | budget_amount, propriétaire et origine explicites |

Inventaire : pas de devise/base ajoutée artificiellement. Deux observations
simultanées d'une même ressource dans le même périmètre sont refusées plutôt
qu'arbitrées. Aucune métrique ni ressource supprimée n'est déduite d'une absence.

`role` garde les splits B02 séparés. Pour afficher une période qui traverse des
splits, le consommateur doit choisir explicitement une politique ; B05 n'offre
aucun wildcard qui les fusionne. `adapter` distingue par exemple la démo synthétique
et la fixture CUR qui ont toutes deux `data_source=synthetic`.

Les tables sont partitionnées par `year`/`month`. Les tables absentes de CLEAN sont
publiées vides avec schéma, et `input_datasets` indique les entrées réellement
fournies. Le catalogue JSON du run expose chaque colonne en types Spark, DuckDB,
et Hive/Glue pour Athena, sa nullabilité et les clés de partition. Les types cloud
ne constituent pas un déploiement validé. Voir [types Athena](https://docs.aws.amazon.com/athena/latest/ug/data-types.html).

## Sommes, nulls et fraîcheur

- `cost_amount` : somme Decimal(38,12) sans arrondi ; crédits négatifs conservés.
- `observed_count` : lignes dont le coût est connu ; `missing_count` : lignes nulles.
- Aucun coût connu : somme NULL et statut `missing`. Un groupe mêlant observations
  et manquants est `partial`. Somme nette nulle avec couverture complète :
  `zero_observed`. Aucun remplissage automatique des dates sans ligne.
- `last_ingested_at` : maximum de l'horodatage d'ingestion des contributeurs ; ce
  n'est ni la date de consommation ni une affirmation de fraîcheur temps réel.
- Réconciliation après relecture Parquet par date/SCOPE : mêmes montants,
  mêmes lignes et mêmes observations pour chacune des trois tables de facturation.
- **Ne jamais additionner les trois agrégats entre eux**, ni leur ajouter OpenCost.

## Formules communes

| KPI | Contrat |
|---|---|
| MTD | somme facturée du premier du mois à la dernière date observée <= as_of, dans un SCOPE et une dimension choisis |
| Forecast EOM | MTD + somme des prévisions des jours strictement après la dernière observation jusqu'au dernier jour du même mois |
| Budget variance | Forecast EOM − dernier budget comparable effectif, NULL si un terme est indisponible |
| Top services | somme par service sur intervalle fermé, décroissante ; NULL en dernier ; API B05 limitée au périmètre global ou service |
| Anomaly count | nombre d'event_id distincts dont le statut est open dans le snapshot filtré |
| CPU request utilization | somme CPU utilisé / somme CPU demandé ; NULL si métrique manquante ou demandé=0 |
| Potential savings | coût mensuel actuel estimé − coût mensuel proposé estimé ; aucune affirmation d'économie réalisée |

`mtd` expose `absent_dates` et `missing_count` jusqu'à `as_of`, et deux indicateurs :
`coverage_complete_through_as_of` pour la fenêtre demandée ; `actuals_complete`
pour la période allant jusqu'à la dernière observation. Les jours suivants non
encore facturés peuvent donc être couverts par une prévision EOM. Un trou historique
antérieur au cutoff bloque EOM. La couverture ne garantit pas que tous les comptes
ou ressources attendus ont été livrés : aucun registre d'exhaustivité source
n'existe encore. Les coûts observés restent visibles avec leurs limites.

`forecast_eom` reçoit **une seule série quotidienne déjà agrégée dans le même
périmètre/devise/base et issue d'un seul run sélectionné**. Le futur consommateur
doit contrôler la provenance, le cutoff et le modèle avant cet appel, puis passer
`actuals_complete` renvoyé par `mtd`. Ce helper scalaire ne sélectionne pas un modèle
ou un run. Les jours hors mois sont exclus ; les dates dupliquées sont refusées ;
une prévision manquante donne NULL, jamais un total partiel présenté comme complet.
Mois vide : NULL. Dernier jour observé en fin de mois : EOM=MTD.
Les fonctions anomalies et économies ont la même précondition de sélection
explicite. Aucun calcul de modèle B06 ou de recommandation B14 n'est ajouté ici.

CPU : moyennes arithmétiques des échantillons aux timestamps fournis, sans pondération
temporelle inventée. Le ratio stocké est DOUBLE, les moyennes sont décimales à 12
positions (arrondi statistique seulement). Les métriques partielles gardent leurs
comptes non nuls ; le ratio est indisponible si un couple CPU manque. L'allocation
reste `allocated_estimate` et son compte de valeurs observées est conservé.

## SQL canonique

Les identifiants `{table}` et `{scope}` sont construits par allowlist interne ;
toutes les valeurs proviennent de paramètres liés `?`. `Scope` exige source,
adaptateur, rôle, USD et base facturée explicites. Aucune conversion FX.

```sql
-- spend.sql ; table choisie selon global/account/service/team
SELECT SUM(cost_amount) AS cost_amount,
       MAX(CASE WHEN observed_count > 0 THEN usage_date END) AS last_observed_date,
       SUM(observed_count) AS observed_count,
       SUM(missing_count) AS missing_count,
       MAX(last_ingested_at) AS last_ingested_at
FROM {table}
WHERE {scope} AND usage_date BETWEEN ? AND ?;
```

Les variantes exactes et exécutées sont [spend.sql](../../data/analytics/sql/spend.sql),
[daily.sql](../../data/analytics/sql/daily.sql), [top_services.sql](../../data/analytics/sql/top_services.sql)
et [budget.sql](../../data/analytics/sql/budget.sql). Les vues transportables
[views.sql](../../data/analytics/sql/views.sql) sont `v_daily_billed`,
`v_daily_service_costs`, `v_k8s_allocation` ; elles conservent toutes les dimensions
de provenance, aucune vue ne fusionne facturation et allocations.
Les valeurs NULL d'équipe restent accessibles dans la table analytique ; la
petite API `Scope` B05 ne fournit pas encore de filtre dédié « équipe inconnue ».

## Budgets versionnés

Configuration d'entrée : `{"version":"1.0","budgets":[]}` par défaut.
Une ligne respecte le contrat B03 et ajoute `data_source`, `adapter`, `role`,
`cost_basis`. `scope_type` vaut global/account/service/team ; global exige `scope_id=*`.
Date d'effet UTC, montants non négatifs, précision représentable, clés ambiguës
refusées. Les versions restent toutes dans Parquet ; `budget_for` utilise
`budget.sql` pour choisir la plus récente à la fin UTC du jour demandé.
Aucun budget global n'est réparti arbitrairement sur les comptes ou services.
La fonction `budget_amount` sert aux configurations JSON validées ; `budget_for`
sert aux données typées du catalogue. Un budget absent donne NULL.

## Exemple et sommes manuelles

Fixtures des tests B05, sans aucun coût réel : le 1er janvier, compte demo/EC2 :
10 (ops) − 2 (équipe NULL) = **8** ; autre compte/S3/ops : **3** ; facture = **11**.
Le 2 janvier : vrai zéro ; le 3 : absence ; le 4 : coût manquant ; février : **7**.
Total des observations : **18**. Correction du 10 en 7 : total **15**, février
reste **7**, ancien snapshot reste **18**. Une allocation Kubernetes de **999**
n'est jamais ajoutée à ces sommes. Les tests vérifient aussi les résultats par
service/compte/équipe, le Parquet réel et les requêtes DuckDB.
