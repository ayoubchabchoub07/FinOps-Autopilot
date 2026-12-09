# Nettoyage AWS et coûts résiduels

> Procédure préparée, **non exécutée**. Depuis le 9 décembre 2026 les six stacks existent en `eu-north-1` (voir [aws-deployment.md](aws-deployment.md), section 0) : cette page est la marche à suivre pour les retirer.

## Ressources qui coûtent même à l'arrêt

| Ressource | Stack | Pourquoi elle coûte | Action de nettoyage |
|---|---|---|---|
| Application Load Balancer | app | facturé à l'heure dès sa création | supprimer la stack `app` |
| Tâches Fargate | app | à la seconde tant que `DesiredCount=1` | repasser à 0, puis supprimer la stack |
| Adresses IP publiques des tâches | app | facturées à l'heure quand les tâches tournent | idem |
| Journaux CloudWatch | pipeline, app | stockage ; rétention 14 jours par défaut | supprimés avec la stack |
| Images ECR | foundation | stockage ; 10 images conservées | vidées à la suppression (`EmptyOnDelete`) |
| Bucket des résultats Athena | data | stockage ; expiration à 7 jours | vider puis supprimer avec la stack |
| **Bucket data lake** | data | stockage versionné | **conservé** (`DeletionPolicy: Retain`) |
| **Groupe Model Registry** | ml | faible | **conservé** (`Retain`) |
| Modèles et prédictions S3 | data (`ml/`) | stockage | dans le bucket conservé |

Il n'y a ni NAT Gateway ni endpoint SageMaker permanent dans les templates.

## Ordre de suppression

`app` → `ai` → `ml` → `pipeline` → `data` → `foundation`, chacun par un Change Set de
suppression revu. Les deux ressources conservées restent après la suppression des
stacks : leur suppression définitive est une décision séparée, à prendre après
vérification qu'une copie des données utiles existe.

## Vérification après nettoyage

- `aws cloudformation list-stacks` : aucune stack `finops-autopilot-*` active.
- Console Billing ou Cost Explorer le lendemain : plus de ligne ELB, ECS, Glue.
- Lister les buckets restants et consigner pourquoi ils sont gardés dans
  [la checklist coûts](cost-and-cleanup-checklist.md).
