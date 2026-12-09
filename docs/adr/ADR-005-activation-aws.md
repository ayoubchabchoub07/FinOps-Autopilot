# ADR-005 — Région AWS, compte, accès aux exports CUR 2.0, quotas et budget maximal

- Statut : **PROPOSED**.
- Gate : **G04** ; échéance selon le plan : **B10–B12**.
- Date de consignation : 2026-11-15.
- Approbateur : utilisateur / approbateur à désigner ; aucune approbation enregistrée.

## Contexte et contraintes

Décision ouverte : Région AWS, compte, accès aux exports CUR 2.0, quotas et budget maximal.
Les informations nécessaires ne sont pas établies dans le dépôt.
D01–D15 restent contraignantes ; aucun choix cloud n'est autorisé par cet ADR.

## Options et éléments à vérifier

Poursuite locale ; démonstration AWS temporaire ; intégration réelle après validation. Exiger compte confidentiel, région, services, estimation complète des coûts, budget, durée, nettoyage et rollback (§3.1). Les alertes Budgets ne sont pas un plafond garanti.

## Décision proposée et repli de développement

**Décision définitive en attente.** Repli prescrit par le plan : Aucun provisionnement ; tests locaux.
Il s'agit d'une cible de développement ; aucun composant correspondant n'est
implémenté par B00 et aucune donnée ou métrique n'est inventée.

## Décision du 2026-12-09 (approuvée par l'utilisateur)

Statut de cette section : **ACCEPTÉE**. Elle remplace le repli « aucun provisionnement ».

| Élément | Valeur |
|---|---|
| Compte | Compte personnel à plan gratuit, rôle `AccountFullAccessRole` (l'identifiant n'est pas consigné dans Git) |
| Région | `eu-north-1`. Seule région autorisée : une politique d'organisation refuse les autres (vérifié sur `us-east-1`, `us-east-2`, `us-west-2`, `eu-central-1`, `eu-west-1`, `eu-west-3`) |
| Environnement | `dev` |
| Plafond de dépense | 30 USD, sur 100 USD de crédit restant d'après `freetier get-account-plan-state` |
| Durée | 7 jours au plus ; la stack `app` est supprimée après chaque démonstration |
| Suppression | L'utilisateur, selon [cleanup.md](../operations/cleanup.md) |
| Données | Synthétiques uniquement ; pas d'export CUR |

**Écart assumé sur la voie de déploiement.** Le guide prescrit les workflows GitHub avec un
second relecteur. L'utilisateur n'a pas les droits d'administration du dépôt, nécessaires
pour créer les environnements protégés. Décision : déployer depuis le poste de travail, une
stack à la fois, par Change Set ; le résumé du Change Set est présenté à l'utilisateur, qui
l'approuve avant toute exécution. Conséquences : pas de second relecteur, pas de rôle de
service CloudFormation tant que `foundation` n'est pas déployée.

**Points ouverts.** Aucun quota SageMaker d'entraînement n'est supérieur à 0 dans ce compte.
Sur un plan gratuit, le compte est fermé à l'épuisement du crédit : le plafond ci-dessus est
une limite de conduite, pas un blocage technique.

## Complément du 2026-12-09 : délégation pour la nuit

Les stacks `data` et `pipeline` ont été exécutées après approbation de chaque Change Set.
L'utilisateur a ensuite demandé de tout déployer sans attendre d'approbation (« deploy
everything », puis une délégation explicite pour la nuit, limitée à ce projet et à ce
compte). Les stacks `ml`, `foundation`, `ai` et `app`, et leurs mises à jour, ont donc
été exécutées sans revue préalable de leur Change Set ; chacune reste décrite dans
[aws-data-ml.md](../evidence/aws-data-ml.md). Le plafond de 30 USD n'a pas changé.

La stack `app` reste en service en continu à la demande de l'utilisateur. Ordre de
grandeur à vérifier dans la facturation : 1,5 à 2 USD par jour (ALB, une tâche Fargate,
adresses IPv4 publiques), soit plus que le plafond si elle tourne un mois entier.

## Approbation et impacts

Avant l'action dépendante, documenter les éléments comparés ci-dessus et obtenir
l'approbation explicite de l'utilisateur ou de l'approbateur désigné.
Consigner date, décision, preuve et impacts. Le repli local permet de poursuivre
le cadrage sans simuler la résolution du gate. G09 reste facultatif.

## Alternatives rejetées

Aucune option encore rejetée par une approbation au titre de ce gate.
Les options contraires à [ADR-001](ADR-001-decisions-validees.md) restent exclues.

## Preuve et documentation

[Plan directeur](../../FINOPS_IMPLEMENTATION_PLAN.md), §3 (G04), §1.3 et batch concerné.
L'[audit B00](../architecture/current-state.md) décrit l'état réel.
Aucune validation expérimentale ou cloud n'est revendiquée.