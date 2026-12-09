# ADR-006 — Modèle Bedrock, droits d'accès, coût et disponibilité Converse/tool use

- Statut : **PROPOSED**.
- Gate : **G05** ; échéance selon le plan : **B11**.
- Date de consignation : 2026-11-15.
- Approbateur : utilisateur / approbateur à désigner ; aucune approbation enregistrée.

## Contexte et contraintes

Décision ouverte : Modèle Bedrock, droits d'accès, coût et disponibilité Converse/tool use.
Les informations nécessaires ne sont pas établies dans le dépôt.
D01–D15 restent contraignantes ; aucun choix cloud n'est autorisé par cet ADR.

## Options et éléments à vérifier

Mock local ; modèle Bedrock compatible après comparaison. Vérifier droits, disponibilité régionale, Converse/tool use, qualité, coût et latence. G04 est nécessaire avant appel payant.

## Décision proposée et repli de développement

**Décision définitive en attente.** Repli prescrit par le plan : Mock déterministe local.
Il s'agit d'une cible de développement ; aucun composant correspondant n'est
implémenté par B00 et aucune donnée ou métrique n'est inventée.

## Décision du 2026-12-09 (approuvée par l'utilisateur)

Statut de cette section : **ACCEPTÉE sous réserve d'un appel réel**.

- Modèle : profil d'inférence `eu.anthropic.claude-haiku-4-5-20251001-v1:0`, région `eu-north-1`.
- Vérifié : le profil est listé `ACTIVE` par `bedrock list-inference-profiles` dans ce compte.
- **Non vérifié** : aucun appel Converse avec outils n'a été fait (il coûte des jetons).
  À confirmer avant de déployer la stack `ai` ; en cas d'échec, revenir ici.

## Constat du 2026-12-09 : Bedrock non utilisable, repli sur le mock

- Appels Converse réels refusés pour tous les modèles essayés : formulaire de cas d'usage
  Anthropic non soumis (Claude), quotas appliqués à 0 (Claude Haiku 4.5 et Amazon Nova).
- La stack `ai` est déployée et autorise le profil `eu.` de Haiku 4.5 ainsi que son modèle
  sous-jacent. Elle n'a donc jamais servi un appel réussi : G05 reste **sans preuve**.
- Décision de repli : `app.yaml` reçoit `LlmProvider` (`bedrock` ou `mock`). La stack `dev`
  tourne en `mock`. Pour passer à Bedrock : soumettre le formulaire, obtenir un quota non
  nul auprès du support AWS, puis redéployer `app` avec `LlmProvider=bedrock`.
- Point à vérifier ce jour-là : le profil `eu.` route vers six régions alors qu'une
  politique d'organisation limite ce compte à `eu-north-1`.

## Approbation et impacts

Avant l'action dépendante, documenter les éléments comparés ci-dessus et obtenir
l'approbation explicite de l'utilisateur ou de l'approbateur désigné.
Consigner date, décision, preuve et impacts. Le repli local permet de poursuivre
le cadrage sans simuler la résolution du gate. G09 reste facultatif.

## Alternatives rejetées

Aucune option encore rejetée par une approbation au titre de ce gate.
Les options contraires à [ADR-001](ADR-001-decisions-validees.md) restent exclues.

## Preuve et documentation

[Plan directeur](../../FINOPS_IMPLEMENTATION_PLAN.md), §3 (G05), §1.3 et batch concerné.
L'[audit B00](../architecture/current-state.md) décrit l'état réel.
Aucune validation expérimentale ou cloud n'est revendiquée.