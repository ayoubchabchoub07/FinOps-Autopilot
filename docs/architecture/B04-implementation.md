# B04 — Plan et journal RAW → CLEAN

Date : 2026-11-20. Autorisation utilisateur : B04 uniquement.
Spec : plan directeur §5 et B04 ; contrats et RAW B03 conservés.
Base propre `3e167b6`, branche locale `batch/b04-raw-to-clean` ; sauvegarde des
109 fichiers suivis dans `.local/backups/B04-preimplementation/`.

## Choix d'exécution

- Le design du plan autorisé est exécuté avec tests d'abord, sans revalidation
  du périmètre. Aucun ETL CURATED, modèle, API métier ou accès cloud.
- Ruling : Spark 4.1.1 / Python 3.13 / Java 17, référence compatible avec les
  versions annoncées pour Glue 6.0 ; conteneur local isolé, aucun job Glue lancé.
  La version de déploiement effective reste un choix cloud PROPOSED en ADR-013.
- Ruling : transformations PySpark DataFrame partagées ; le lanceur local lit
  les objets B03 vérifiés. Pas d'import awsglue/boto3, pas de double ETL.
- Ruling : un plan de sélection explicite décrit chaque objet RAW, une portée
  stable de fichier/partition et un numéro de révision. Pour CUR, la dernière
  révision **remplace toute la partition**, même si les IDs natifs changent.
  Une ligne invalide dans la dernière version ne réactive pas une ancienne valeur.
- Ruling : snapshots CLEAN immuables adressés par les hashes d'entrée et la
  configuration. Pas d'append à une table existante ni d'overwrite RAW/CLEAN.
  Rejouer exactement le même plan retourne le snapshot complet déjà vérifié.
- Ruling : Decimal(38,12), rejet explicite si une valeur ne peut être représentée
  exactement ; aucune troncature/arrondi implicite. USD démo et bases séparées.
- Ruling : tags JSON validés, équipe issue uniquement de la clé `team` explicitement
  autorisée ; service inconnu conservé après trim, mapping connu explicite.

## Séquence et vérifications

1. Préserver et tester baseline ; environnement Spark local verrouillé.
2. Tests de normalisation, invalides, crédits, manquants et projections B03.
3. Validation de RAW et sélection des révisions, comptabilité exhaustive.
4. Écriture Parquet partitionnée, quarantine et rapport, seuil bloquant publication,
   replay sûr et tests d'intégration réels sur fichiers B03.
5. Revue, non-régression B01–B03, docs/ADR/preuves ; arrêt avant B05.

Pre-flight : B03 est strict à l'entrée mais un ETL doit encore contrôler les lignes
et ses mappings. Les fixtures d'erreurs ETL sont déclarées artificielles et scellées
pour tester les rejets ; elles ne sont pas présentées comme ingestions B03 acceptées.
Les `raw_path` absolus B03 ne sont pas utilisés pour lire les objets : le lecteur
vérifie les fichiers voisins du manifeste sélectionné et leurs hashes.

## Journal

20 novembre : sauvegarde initiale, baseline 65 tests + 15 sous-tests, tests B04
en échec avant implémentation, première suite Spark verte (69 tests + 15 sous-tests).
Première exécution des sept objets B03 : 2 195 lignes acceptées. Interruption de
session pendant la revue ; ces fichiers ont été conservés.

23 novembre : archive de reprise de 123 fichiers, sans reset. La revue a exposé
quatre cas limites : conversion des tags en chaînes, Parquet sans schéma lorsque
tout est rejeté sous seuil permissif, lignes CSV vides et mode timestamp NTZ.
Tests en échec reproduits puis correctifs ciblés ; suite Spark finale : 73 tests
+ 15 sous-tests, code 0. Les sources et preuves B01–B03 restent préservées.
Les résultats complets, la démonstration et les empreintes figurent dans
[le rapport B04](../evidence/B04.md). Arrêt avant B05.
