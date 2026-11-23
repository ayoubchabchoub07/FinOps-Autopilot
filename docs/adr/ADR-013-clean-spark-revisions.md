# ADR-013 — PySpark local, révisions et publication CLEAN

- Statut : **PROPOSED** ; conventions locales exécutées dans le B04 autorisé.
- Date : 2026-11-20. Approbateur définitif : utilisateur, validation non enregistrée.
- Complément local vérifié le 2026-11-23 : tags stricts, timestamps LTZ et Parquet vide.
- Contexte : RAW B03 immuable, métadonnées d'ingestion séparées, aucun connecteur AWS.

## Runtime et partage du code

Spark **4.1.1**, Python **3.13**, Java **17** dans un conteneur local à images
épinglées et dépendances Python verrouillées par hashes. Cette matrice correspond
à celle documentée pour [Glue 6.0](https://docs.aws.amazon.com/glue/latest/dg/release-notes.html).
[PySpark 4.1.1](https://spark.apache.org/docs/4.1.1/api/python/getting_started/install.html)
supporte Python >=3.10 et Java >=17. Le runtime local ne contient aucun SDK AWS.
Le choix de version pour un futur déploiement Glue reste à approuver ; aucun job
ou benchmark Glue n'est revendiqué. Pas de modification Java/Python globale du poste.

`normalize(frame, dataset)` est la transformation Spark partagée sans I/O, SDK ou
master imposé. Elle reçoit un DataFrame de lignes natives et de métadonnées.
Le lanceur local construit ce DataFrame après vérification des objets B03.
Un futur lecteur Glue devra construire la même enveloppe distribuée et appeler
la même fonction ; aucun deuxième ETL ni support Glue complet n'est déclaré ici.

## Identité et révisions

Une sélection explicite donne à chaque objet un `scope` stable (export/partition)
et une révision entière. La dernière révision remplace **tout** le fichier de ce
scope, au sein du même dataset/source/adaptateur/rôle. Cela couvre les exports CUR
dont les identifiants changent entre versions. L'ordre de répertoire et l'heure
d'ingestion ne déterminent pas la version métier. Un conflit de même révision
ou une sélection dupliquée est refusé.

Les IDs CUR ne sont uniques que dans leur partition ; voir
[AWS](https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-identity.html).
Deux scopes distincts restent distincts : le plan doit donc représenter des
partitions non chevauchantes et utiliser le même scope lors d'une correction.
Le pipeline ne peut pas deviner que deux scopes mal déclarés désignent la même
facture. La sélection complète courante, pas seulement le delta, doit être fournie
pour publier un snapshot complet. Les dates/partitions modifiées sont réécrites
dans un nouveau snapshot, sans écraser les snapshots précédents.

Dans la dernière version, doublons identiques : un gagnant déterministe ; toutes
les autres lignes sont tracées comme `DUPLICATE_IDENTICAL`. Doublons conflictuels :
toutes les lignes concernées sont rejetées, jamais une valeur choisie arbitrairement.
Une correction invalide ne réactive pas une ancienne version devenue obsolète.

## Types et qualité

Parquet typé : timestamps UTC, dates, longs pour les bytes, maps pour tags/couverture,
arrays pour flags, **Decimal(38,12)** pour montants et métriques décimales. Toute
valeur hors précision/échelle est rejetée, jamais arrondie implicitement. Cela
spécialise le contrat logique décimal exact B03 ; un changement d'échelle exigera
une version de schéma et de transformation explicite. Les crédits sont conservés.
Les noms connus sont mappés explicitement, les noms inconnus sont préservés après
trim ; équipe issue uniquement du tag `team`, aucun rattachement deviné.
Les tags doivent être un objet JSON à valeurs chaînes et clés uniques : une valeur
numérique ou imbriquée ne devient pas artificiellement un nom d'équipe.
La transformation exige une session UTC et `spark.sql.timestampType=TIMESTAMP_LTZ` ;
le lanceur impose ces réglages avant publication, avec stockage Parquet en microsecondes.
Cela évite qu'un runtime configuré en NTZ ignore les offsets des timestamps sources.

Seuil local par défaut : zéro ligne invalide. Le ratio autorisé est explicite et
inclus dans l'identité du run. Les doublons strictement identiques sont comptés
mais ne pénalisent pas le seuil ; les conflits le pénalisent. Aucune donnée perdue
dans le comptage : RAW = acceptées + rejetées + lignes de versions supplantées.

## Publication et reprise

Snapshots adressés par les entrées vérifiées, révisions, politique, code et version
Spark. Aucun append ou overwrite. Rapport, quarantine et empreintes d'artefacts,
puis marqueur de complétude. CLEAN n'est écrit que si le seuil passe ; une écriture
interrompue ne fournit pas de run complet. Le consommateur doit lire uniquement
les chemins d'un rapport PASS dont le marqueur et les hashes sont valides.
Une table entièrement rejetée mais autorisée par un seuil explicite conserve un
fichier Parquet vide typé, incluant `year`/`month` ; aucun dossier de partition
temporelle n'est inventé en l'absence de ligne.

Un replay vérifie les sources et artefacts puis réutilise le run, sans nouveau
timestamp ni doublon. Un dossier incomplet ou corrompu est conservé et refusé ;
aucun nettoyage automatique. La publication multi-fichier n'est pas une transaction
S3 ; ses garanties cloud, catalogage, IAM et gestion de rétention restent à décider
dans les batches autorisés correspondants. Ne pas additionner plusieurs snapshots.

Preuves : [B04](../evidence/B04.md), [runbook](../operations/raw-to-clean.md).
G01/G02 et les gates cloud restent ouverts. Aucun B05 ni accès AWS autorisé ici.
