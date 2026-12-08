# Runbook AWS — préparation uniquement

> **Aucun déploiement AWS n'a été effectué.** Ce document décrit la procédure prévue.
> Elle n'a pas été exécutée et doit être relue lors de la première activation.
> Aucune commande ci-dessous ne doit être lancée sans les préconditions de la section 1.

## 1. Préconditions (gate G04, puis G05 et G06)

L'utilisateur confirme explicitement, par écrit dans l'ADR concerné :

- le compte (sans publier son numéro) et la région ;
- le plafond de dépense et l'adresse d'alerte ; un AWS Budget **alerte, il n'arrête rien** ;
- les services activés, la durée d'activation et la date de nettoyage ;
- pour l'assistant : le modèle Bedrock retenu (G05) ;
- pour l'application : certificat, plage d'adresses autorisée, authentification (G06).

Vérifications en lecture seule, après configuration d'un profil temporaire :

```bash
aws sts get-caller-identity
aws cloudformation describe-stacks --stack-name finops-autopilot-data-dev
```

## 2. Contrôles locaux obligatoires avant tout appel AWS

```powershell
python scripts/policy.py     # cfn-lint, cfn-guard, OPA ; aucun accès AWS
python scripts/tasks.py test
```

## 3. Ordre des stacks

| Ordre | Stack | Contenu | Coût quand elle existe |
|---|---|---|---|
| 1 | `foundation` | rôles OIDC preview/deploy, dépôts ECR, budget | stockage ECR des images |
| 2 | `data` | buckets, base Glue, workgroup Athena | stockage S3, requêtes Athena au volume |
| 3 | `pipeline` | jobs Glue, Step Functions, planification **désactivée** | à l'exécution des jobs, logs |
| 4 | `ml` | rôle SageMaker, groupe Model Registry | à l'exécution des jobs |
| 5 | `ai` | politique d'invocation d'**un** modèle Bedrock | par appel |
| 6 | `app` | VPC, ALB HTTPS, ECS Fargate (`DesiredCount=0`) | **ALB facturé en continu**, tâches à l'usage |

Chaque stack passe par : fichier de paramètres local (jamais dans Git) → workflow
`preview-infra` (crée un Change Set, ne peut pas l'exécuter) → revue humaine du Change
Set → workflow `deploy-manual` (environnement GitHub protégé, autre approbateur, saisie
de `EXECUTE`).

## 4. Ce qui reste à écrire avant B11

Voir le guide de passation [aws-deployment.md](aws-deployment.md), qui fait foi.
Ces éléments sont **absents du dépôt** et bloquent une exécution réelle (état au
2026-12-08 ; la lecture des jetons depuis un secret et le câblage Bedrock sont faits) :

- points d'entrée Glue `glue_raw_to_clean.py` / `glue_clean_to_curated.py` qui appellent
  les transformations partagées `data.etl` ;
- datasource Athena de Grafana (le plugin s'installe par argument de build) ;
- les orchestrateurs `data/etl` travaillent sur disque local : leur couche d'accès est à
  adapter à S3 avant d'écrire les points d'entrée Glue.

## 5. Activation et arrêt de l'application

`DesiredCount` passe de 0 à 1 par un Change Set revu, jamais par une commande directe.
Remettre 0 arrête les tâches ; l'ALB, les logs, les images et le stockage continuent
d'être facturés. Voir [nettoyage](cleanup.md) et [retour arrière](rollback.md).
