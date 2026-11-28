# Lancer B05 localement — CLEAN → CURATED → DuckDB

Prérequis : Python 3.13, environnement `uv sync --frozen`, Docker Desktop démarré,
et un snapshot CLEAN complet PASS produit selon [B04](raw-to-clean.md).
La construction de l'image télécharge les dépendances ; le job tourne sans réseau,
sans accès AWS, avec 2 CPU, 4 Gio et utilisateur non root.

Depuis la racine du dépôt dans PowerShell :

```powershell
python scripts/etl.py test
$cleanRun = '<run_id du rapport B04 choisi explicitement>'
python scripts/etl.py curate --clean-root .local/B04-output --clean-run-id $cleanRun --output .local/B05-output
```

Pour fournir des budgets réels ou de démonstration explicitement documentés :

```powershell
python scripts/etl.py curate --clean-root .local/B04-output --clean-run-id $cleanRun --output .local/B05-output --budgets data/analytics/budgets.example.json
```

Le fichier d'exemple est **vide**, aucun budget n'est inventé. Les tests possèdent
leurs propres montants artificiels. Chaque changement de configuration crée un run.
Le JSON final affiche `run_id`, `status`, comptes et résultats de réconciliation.

Dans `.local/B05-output/` :

- `curated/<run_id>/<table>/year=.../month=.../` : Parquet des six tables.
- `runs/<run_id>/quality_report.json` : entrée, identité, volumes, empreintes.
- `runs/<run_id>/catalog.json` : schémas SQL DuckDB et mapping Glue/Athena.
- `runs/<run_id>/views.sql` : vues archivées pour ce snapshot.
- `runs/<run_id>/COMPLETED` : hash du rapport publié.

Une table vide possède un Parquet typé hors partitions, sans date fictive.
Rejouer exactement la commande conserve le run et ses octets. Une correction
nécessite **un nouveau snapshot CLEAN complet incluant toutes les périodes**.
CURATED recalcule ses partitions dans un nouveau run, sans additionner l'ancien.
Ne jamais fournir seulement un delta en le présentant comme snapshot complet.

## Interroger un snapshot

```powershell
$curatedRun = '<run_id B05 affiché>'
.venv/Scripts/python.exe -m data.analytics --root .local/B05-output --run-id $curatedRun --data-source synthetic --adapter synthetic --role train --cost-basis unblended --as-of 2025-01-31
```

Choisir un rôle et une date présents dans les données ; une période vide doit
retourner NULL avec couverture indisponible. Le CLI expose MTD, fraîcheur, dates
absentes et la provenance. Pour service/compte/équipe, utiliser `--scope-type`
et `--scope-id`. Aucune inférence à partir d'un nom de compte.

API Python pour une consommation locale contrôlée :

```python
from data.analytics.catalog import connect
from data.analytics.kpis import Scope, mtd, budget_for, top_services

scope = Scope('synthetic', 'synthetic', 'train', 'USD', 'unblended')
with connect('.local/B05-output', '<run_id>') as conn:
    print(mtd(conn, scope, '2025-01-31'))
    print(budget_for(conn, scope, '2025-01-31'))
    print(top_services(conn, scope, '2025-01-01', '2025-01-31'))
```

Le catalogue ouvre les Parquet vérifiés en vues locales. La connexion DuckDB est
compatible avec les chemins Windows longs : le lecteur utilise un préfixe natif
étendu sans modifier la configuration du système. La connexion reste
un outil de développement de confiance ; **ce n'est pas le validateur de SQL LLM**,
ni un mécanisme d'autorisation multi-utilisateur. Ces contrôles appartiennent à B08.
Les secrets, AWS, modèles et API métier ne sont pas nécessaires.

## Échecs et reprise

Rapport non PASS, marqueur manquant, chemin hors racine ou hash divergent : refus.
Un run incomplet/corrompu reste préservé pour diagnostic ; pas de suppression
automatique ni d'écrasement. Réexécuter vers **une nouvelle racine de sortie** après
correction, ou sélectionner un autre snapshot CLEAN valide. Une publication
concurrente du même run peut être refusée tant que la première n'est pas complète.

La vérification des hashes détecte les altérations accidentelles ; elle n'est pas
une signature face à un attaquant ayant accès en écriture au dépôt et aux rapports.
Le catalogue local n'apporte ni verrou de lecture pendant une mutation externe,
ni garantie transactionnelle S3. Conserver les snapshots publiés en lecture seule.

## Vérifier

```powershell
python scripts/etl.py test
python scripts/tasks.py test
python scripts/tasks.py lint
python scripts/tasks.py format-check
```

La suite du venv ignore explicitement les tests Spark si PySpark est absent ;
**seule la suite Docker prouve Spark**. Les résultats exécutés et limites sont
dans [B05](../evidence/B05.md), les définitions dans [kpis.md](../data-contracts/kpis.md).
B06 et les batches cloud nécessitent une autorisation distincte.
