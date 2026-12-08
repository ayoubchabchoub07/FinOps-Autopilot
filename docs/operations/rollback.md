# Retour arrière

> Procédure préparée, **non exécutée sur AWS**. La partie locale est vérifiée.

## Principe : trois couches indépendantes

| Couche | Ce qu'un retour arrière touche | Ce qu'il ne touche jamais |
|---|---|---|
| Application | image de conteneur, définition de tâche | données, modèles |
| Infrastructure | paramètres et ressources d'une stack | bucket data lake et Model Registry (`Retain`) |
| Données | sélection du snapshot servi | les snapshots eux-mêmes, immuables |

## Local (vérifié)

Les snapshots CLEAN, CURATED et les runs ML ne sont jamais écrasés. Revenir à un état
précédent consiste à remettre les identifiants précédents dans `.env`
(`FINOPS_CURATED_RUN_ID`, `FINOPS_ML_RUN_ID`), puis `python scripts/tasks.py dev`.
L'API refuse un run ML entraîné sur un autre snapshot CURATED que celui configuré.

## AWS (à exécuter seulement après autorisation)

1. **Application :** nouveau Change Set avec le digest d'image précédent. Le service ECS
   active le disjoncteur de déploiement avec retour automatique.
2. **Infrastructure :** CloudFormation annule seul une mise à jour en échec. Pour revenir
   sur une mise à jour réussie : Change Set avec le fichier de paramètres du commit
   précédent, revu et approuvé comme tout autre.
3. **Données :** rejouer le pipeline sur la sélection RAW précédente ; RAW n'est jamais
   modifié et les versions S3 non courantes sont gardées 30 jours.
4. **Changement proposé par l'agent :** si la vérification après exécution échoue
   (paramètres observés différents de ceux revus), ouvrir une PR inverse ; elle suit le
   même circuit PR → Change Set → approbation.

Un retour arrière ne doit jamais passer par `delete-stack` sur `data` ou `ml`.
