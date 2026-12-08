# Checklist coûts et nettoyage

> À remplir lors d'une activation AWS réelle. **Aucune ligne n'est cochée : rien n'a été
> déployé.** Les montants à reporter sont des valeurs mesurées, jamais des estimations.

## Avant activation

- [ ] Gate G04 approuvé et daté dans ADR-005 (compte, région, plafond, durée).
- [ ] Budget AWS créé avec alertes 50 / 80 / 100 % et adresse vérifiée.
- [ ] `python scripts/policy.py` : PASS sur le commit déployé.
- [ ] Date et responsable du nettoyage fixés.

## Pendant

- [ ] Planification quotidienne laissée `DISABLED` sauf décision contraire.
- [ ] `DesiredCount` remis à 0 après chaque démonstration.
- [ ] Identifiants de run, durées Glue, octets scannés par Athena et nombre d'appels
      Bedrock relevés dans `docs/evidence/aws-data-ml.md`.

## Après

- [ ] Stacks supprimées dans l'ordre de [cleanup.md](cleanup.md).
- [ ] Ressources conservées listées ici avec leur justification :
- [ ] Coût réel relevé dans la console de facturation : ____ USD (date du relevé : ____).
- [ ] Aucune clé d'accès permanente créée ; rôles OIDC uniquement.
