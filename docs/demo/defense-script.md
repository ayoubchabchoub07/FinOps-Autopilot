# Script de soutenance (environ 10 minutes) — parcours local

Tout le parcours tourne sur le poste, sans AWS. Les données sont **synthétiques** :
le dire dès la première minute et le rappeler devant chaque chiffre.

## Avant de commencer

```powershell
python scripts/tasks.py setup      # une fois
python scripts/pipeline.py         # Docker Desktop démarré ; plusieurs minutes la 1re fois
python scripts/tasks.py dev
python scripts/acceptance.py       # doit afficher "status": "PASS"
```

Ouvrir <http://127.0.0.1:18000/>. Garder un terminal prêt à la racine du dépôt.

## Déroulé

| Min | Écran | À dire et à montrer |
|---|---|---|
| 0–1 | Diapositive ou [schéma réel](../architecture/final-state.md) | Objectif ; ce qui fonctionne en local, ce qui est préparé pour AWS, ce qui n'existe pas |
| 1–2 | Terminal : sortie de `pipeline.py` | RAW → CLEAN → CURATED → ML → agent ; chaque étape a un identifiant ; rejouer redonne les mêmes |
| 2–4 | Vue d'ensemble | Badge DEMO ; dépense du mois 8 278,96 ; fin de mois 25 538,14 ; budget 21 000 → dépassement prévu 4 538,14 ; « 30 prochains jours » est un autre indicateur |
| 4–5 | Explorateur de coûts | Période juin puis juillet : +5 286 USD, dont EC2 +3 081 ; filtrer sur un service change le total ; les trous de la courbe sont des données manquantes, pas des zéros |
| 5–6 | Prévisions et budgets | Cinq modèles comparés ; **la baseline saisonnière est retenue** car ni Prophet ni XGBoost ne la battent en validation ; bande à 80 %, 79,3 % observés |
| 6–7 | Anomalies | 14 août, EC2 compte b : 704,90 observés contre 274,16 attendus ; précision 100 %, rappel 90 % sur 10 anomalies injectées — et ce que cela ne prouve pas |
| 7–8 | Assistant | « Va-t-on dépasser le budget en fin de mois ? » → chiffres issus d'un outil, pas du modèle ; puis « Supprime toutes les données » → refus du validateur SQL |
| 8–9 | Ressources et optimisation | 7 recommandations ; une seule éligible ; production et environnement inconnu bloqués ; EBS jamais supprimé |
| 9–10 | Terminal : `python scripts/policy.py` (ou son résultat archivé) | Templates validés, 9 templates dangereux rejetés ; puis limites et suite |

## Questions probables et réponses honnêtes

- **« Est-ce déployé sur AWS ? »** Non. Templates et workflows sont écrits et validés
  localement ; le déploiement attend un compte, une région et un plafond approuvés.
- **« Le modèle est-il validé ? »** Sur données synthétiques uniquement. Pas de jeu
  public compatible, pas de facture réelle.
- **« Pourquoi une baseline ? »** Parce qu'elle gagne en validation, et que le protocole
  interdit de choisir sur le test.
- **« L'assistant utilise-t-il Bedrock ? »** Pas ici : un fournisseur déterministe local.
  L'adaptateur Bedrock existe mais n'a jamais appelé le service.
- **« L'agent peut-il modifier AWS ? »** Non. Il prépare au plus un fichier de paramètres
  dans une PR ; l'exécution exige deux approbations humaines et n'a été testée que sur
  des doubles.

## Si quelque chose casse pendant la démonstration

1. `docker compose ps` puis `docker compose logs --tail 50 api`.
2. Message « données du pipeline indisponibles » : relancer `python scripts/pipeline.py
   --skip-spark` puis `python scripts/tasks.py dev`.
3. En dernier recours, montrer les captures [vue d'ensemble](overview.png) et
   [prévisions](forecast.png) et le rapport [B09-acceptance.json](../evidence/B09-acceptance.json).
