# B04 — RAW → CLEAN avec Spark local

Prérequis : Docker Desktop démarré en mode Linux et Python pour le lanceur.
Java et Spark sont fournis dans l'image ; aucune installation Java sur Windows.
La construction initiale télécharge environ 455 Mo pour PySpark, plus les images
Python/Java ; prévoir du temps et de l'espace disque. Les exécutions utilisent
`--network none`, 2 CPU, 4 Gio maximum, utilisateur non root, sans credentials AWS.

## Tester

```powershell
python scripts/etl.py test
# Équivalent PowerShell : scripts/etl-test.ps1
```

Le lanceur construit l'image verrouillée puis exécute tous les tests `data/tests`
(B02/B03/B04) dans une vraie JVM Spark. Il propage les codes de sortie.
`python scripts/tasks.py test` continue de tester l'application dans le venv B01 ;
les tests Spark y sont explicitement SKIPPED si PySpark n'est pas installé.
Ce skip n'est pas une preuve de réussite B04 : la commande dédiée est obligatoire
et est ajoutée au workflow CI local existant (déclenchement distant non attesté).

## Préparer une sélection de RAW

Utiliser les objets B03 existants, jamais un CSV modifié dans `data/raw/`.
Créer un fichier JSON hors du dossier de sortie, par exemple `.local/b04-plan.json` :

```json
{
  "version": "1.0",
  "objects": [
    {
      "path": "cloud_costs/public/public/REMPLACER_PAR_OBJECT_ID/ingestion_manifest.json",
      "scope": "public-demo-partition",
      "revision": 1
    }
  ]
}
```

Remplacer le chemin par le chemin relatif réel du manifeste d'ingestion sous la
racine RAW. Lister les objets :

```powershell
Get-ChildItem data/raw -Recurse -Filter ingestion_manifest.json | Select-Object FullName
```

Chaque scope représente un fichier/une partition native stable, avec sa période
et son export dans le nom lorsqu'il s'agit de CUR. Pour une correction, conserver
le scope et augmenter la révision. Inclure les objets historiques pour tracer les
lignes supplantées ; seule la dernière version contribue à CLEAN. Ne pas créer
un nouveau scope pour la même facture corrigée. Les scopes distincts doivent
représenter des périmètres non chevauchants. Le plan contient toute la sélection
du snapshot souhaité, pas seulement les derniers fichiers modifiés.

## Exécuter

```powershell
python scripts/etl.py run --raw-root data/raw --plan .local/b04-plan.json --output data/lake
```

RAW et le plan sont montés en lecture seule ; seule la sortie est montée en
écriture. Les chemins RAW/CLEAN doivent être disjoints. Sous Linux, le dossier de
sortie doit être inscriptible par l'UID 10001 de l'image ; utiliser un répertoire
local dédié avec des permissions adaptées. Le script ne change pas vos ACL.

Le seuil est strict par défaut. Un seuil différent doit être délibéré et visible :

```powershell
python scripts/etl.py run --raw-root data/raw --plan .local/b04-plan.json --output data/lake --max-invalid-ratio 0.01
```

`0.01` autorise au maximum 1 % de lignes invalides parmi les lignes des versions
sélectionnées. Les doublons identiques sont exclus du numérateur, pas les conflits.
Un changement du seuil crée une autre identité de run, sans modifier l'ancien.

## Lire les résultats

```text
data/lake/
  runs/<run_id>/quality_report.json
  runs/<run_id>/COMPLETED
  quarantine/<run_id>/<dataset>/*.json
  clean/<run_id>/<dataset>/year=YYYY/month=M/*.parquet
```

Le rapport contient sources/hashes/révisions, schémas, raisons et comptages par
dataset, ratio, seuil (dans identity), chemins et hashes de fichiers publiés.
Pour une table sans ligne acceptée sous un seuil permissif, un fichier Parquet
vide typé est écrit à la racine de la table, avec les colonnes `year`/`month`.
`accepted_rows` compte les lignes uniques valides, `rejected_rows` inclut invalides
et doublons ; `superseded_rows` compte les versions remplacées. Toujours :
`raw_rows = accepted_rows + rejected_rows + superseded_rows`.

La quarantine garde la représentation de la ligne source, son numéro, source_file,
ingestion_run_id, objet RAW, scope, révision et raisons. Les labels synthétiques
restent hors ETL. OpenCost écrit `k8s_usage`, sans créer de dépense `cloud_costs`.
L'inventaire reste un snapshot distinct, sans métrique inventée.

Si le seuil échoue : code 3, rapport `REJECTED`, quarantine conservée et aucune
sortie CLEAN. Erreur d'intégrité ou de plan : code 2, traitement refusé. Une erreur
structurelle qui empêche de compter les lignes (JSON illisible, headers CSV
dupliqués, hash altéré) arrête le job avant toute publication ; ne pas inventer un
nombre de rejets. Les erreurs de champ et de largeur de ligne sont mises en quarantine.
Les lignes CSV physiquement vides sont ignorées comme dans B03 ; une ligne de
champs vides délimités reste une observation à contrôler.

Rejouer exactement la commande vérifie et réutilise le même snapshot. Une corruption
ou un dossier incomplet n'est jamais écrasé : diagnostiquer avant toute intervention.
Ne pas sommer plusieurs runs CLEAN ; sélectionner un seul rapport PASS complet.
Une sortie interrompue peut contenir des fichiers partiels mais n'est pas publiée
tant que le marqueur final et les hashes du rapport ne sont pas valides.

## Réutilisation du code

`data.etl.transform.normalize(frame, dataset)` est partagé local/Glue et ne lit ni
n'écrit de fichier. Le DataFrame d'enveloppes porte les valeurs natives et la
provenance ; il est créé localement par `inputs.read_plan` et `envelope_frame`.
Le lecteur local charge les petits objets de démonstration en mémoire du driver.
La fonction partagée exige une session UTC et le type `TIMESTAMP_LTZ` ; le lanceur
les configure avant traitement. Les tags JSON exigent des valeurs chaînes et des
clés uniques, sans conversion implicite de nombres ou d'objets en noms d'équipe.
Pour une lecture distribuée Glue, adapter l'I/O à cette enveloppe, sans recopier
les règles de transformation. Compatibilité cloud non exécutée ni revendiquée.

[Décisions ADR-013](../adr/ADR-013-clean-spark-revisions.md),
[preuves B04](../evidence/B04.md). B05 n'est pas lancé par ce batch.
