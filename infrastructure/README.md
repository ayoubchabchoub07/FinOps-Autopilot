# Infrastructure — CloudFormation uniquement

**Rien ici n'a été déployé.** Les templates sont validés localement ; leur comportement
sur AWS n'est pas démontré.

| Fichier | Rôle |
|---|---|
| `cloudformation/foundation.yaml` | rôles GitHub OIDC (preview ≠ deploy), ECR ; le budget est créé par l'API Budgets, hors template |
| `cloudformation/data.yaml` | data lake S3, résultats Athena, Glue, workgroup plafonné |
| `cloudformation/pipeline.yaml` | jobs Glue, Step Functions, planification désactivée |
| `cloudformation/ml.yaml` | rôle SageMaker, Model Registry, aucun endpoint |
| `cloudformation/ai.yaml` | droit d'invoquer un seul modèle Bedrock |
| `cloudformation/app.yaml` | VPC, ALB HTTPS, ECS Fargate à la demande |
| `cloudformation/demo-optimizable.yaml` | stack non critique pour la démonstration de l'agent |
| `parameters/*.example.json` | modèles de paramètres, sans valeur réelle |
| `guard/security.guard` | règles CloudFormation Guard |
| `guard/tests/negative.yaml` | templates volontairement dangereux, qui doivent échouer |
| `tools.Dockerfile` | image cfn-lint + cfn-guard + OPA |

## Vérifier

```powershell
python scripts/policy.py
```

La commande construit l'image d'outils puis exécute, sans réseau et sans identifiants :
cfn-lint sur chaque template, les règles Guard (les sept templates doivent passer, les
neuf cas négatifs doivent échouer sur la règle attendue) et les politiques OPA de l'agent.

Déploiement : voir [le runbook AWS](../docs/operations/aws-runbook.md). Aucune commande
de création, d'exécution ou de suppression ne figure dans ce fichier, volontairement.
