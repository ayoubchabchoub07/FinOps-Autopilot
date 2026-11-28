# ADR-014 — CURATED local, catalogue et KPI communs

- Statut : **PROPOSED** ; conventions locales exécutées dans B05 autorisé.
- Date : 2026-11-28. Approbateur définitif : utilisateur, approbation non enregistrée.
- Contexte : snapshots CLEAN B04 immuables et contrats B03 ; aucune connexion AWS.

## Décision locale et alternatives

Un run CURATED lit **un snapshot CLEAN complet** dont le rapport PASS, le marqueur
et toutes les empreintes sont vérifiés. Il recalcule les tables et périodes dans
un nouveau snapshot adressé par les entrées, les budgets, le code et Spark.
Un replay identique vérifie et retourne ce snapshot sans append. Les anciennes
périodes sont conservées car l'entrée est complète, pas un delta. Le calcul
incrémental des seules partitions modifiées est reporté : plus complexe et sans
bénéfice démontré au volume local. Coût du choix : davantage de calcul et stockage.

Comme ADR-013, un run interrompu reste préservé et refusé ; aucun nettoyage
automatique. Reprendre vers une nouvelle racine de sortie. Un lancement concurrent
du même run peut être refusé tant que le premier n'a pas publié son marqueur.
Il n'existe pas de transaction S3 ni de verrou distribué dans cette livraison.

## Dimensions et qualité

Les cinq dimensions `data_source`, `adapter`, `role`, `currency`, `cost_basis`
restent présentes dans tous les agrégats de coûts. Elles évitent d'additionner
des fixtures concurrentes, des sources incompatibles et des splits ML distincts.
Les clés métier spécifiques et les limites de filtrage sont décrites dans
[kpis.md](../data-contracts/kpis.md). Une équipe inconnue reste SQL NULL.

Sommes exactes Decimal(38,12), mode Spark ANSI pour refuser les dépassements.
La réconciliation relit les fichiers Parquet écrits et compare montants et comptes
de lignes par jour, source, adaptateur, rôle, devise et base. Aucun arrondi monétaire.
Les moyennes K8s sont des moyennes d'échantillons ; elles ne prétendent pas couvrir
une durée continue. Un ratio CPU exige des métriques complètes et un dénominateur
positif. Les allocations OpenCost sont dans une table et une vue séparées.

## Catalogue et budgets

DuckDB 1.4.3 est verrouillé dans les environnements de test et Spark ; `pytz`
2025.2 est requis pour relire les timestamps UTC en Python. Le catalogue publié
décrit les types Spark, DuckDB et Glue/Athena et les partitions année/mois.
Les vues archivées sont relues depuis le snapshot vérifié ; modifier les vues du
checkout ne change pas une publication passée.

Les budgets sont une configuration explicite, vide par défaut, étendant le contrat
B03 avec source/adaptateur/rôle/base. La révision comparable la plus récente dont
`effective_at` est antérieur à la fin du jour demandé s'applique. Aucune répartition
implicite d'un budget global vers une équipe/service/compte. G07 reste ouvert.

Les fonctions forecast/anomalies/économies acceptent des entrées déjà sélectionnées
dans un même périmètre ; elles ne produisent aucun modèle ni recommandation.
La projection EOM exige des prévisions pour tous les jours restants du mois.

## Impacts et preuves

Le mapping cloud est documentaire, sans ressources Glue, Athena ou S3 créées.
La matrice cloud et les garanties de publication distribuée restent à valider dans
les batches autorisés. Aucune approbation G01/G02/G04/G07 n'est déduite de B05.

- [Contrat KPI et SQL](../data-contracts/kpis.md).
- [Runbook](../operations/clean-to-curated.md).
- [Preuves B05](../evidence/B05.md).
- Types Athena : [documentation AWS](https://docs.aws.amazon.com/athena/latest/ug/data-types.html).
- Parquet DuckDB : [documentation 1.4](https://duckdb.org/docs/1.4/data/parquet/overview.html).
