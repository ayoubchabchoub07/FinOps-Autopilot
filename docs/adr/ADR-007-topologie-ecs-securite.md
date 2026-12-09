# ADR-007 — Topologie ECS Fargate, HTTPS, AuthN/AuthZ, accès Grafana et budget réseau

- Statut : **PROPOSED**.
- Gate : **G06** ; échéance selon le plan : **B12**.
- Date de consignation : 2026-11-15.
- Approbateur : utilisateur / approbateur à désigner ; aucune approbation enregistrée.

## Contexte et contraintes

Décision ouverte : Topologie ECS Fargate, HTTPS, AuthN/AuthZ, accès Grafana et budget réseau.
Les informations nécessaires ne sont pas établies dans le dépôt.
D01–D15 restent contraignantes ; aucun choix cloud n'est autorisé par cet ADR.

## Options et éléments à vérifier

Compose local ; ECS Fargate avec répartition Web/API/Grafana à définir. Comparer les options ALB, NAT et endpoints selon besoins et coûts. Exiger HTTPS, AuthN/AuthZ, protection Grafana et procédure d'arrêt.

## Décision proposée et repli de développement

**Décision définitive en attente.** Repli prescrit par le plan : Compose local ; infrastructure CloudFormation paramétrable.
Il s'agit d'une cible de développement ; aucun composant correspondant n'est
implémenté par B00 et aucune donnée ou métrique n'est inventée.

## Proposition réseau reprise d'ADR-015 (ajout du 2026-12-08)

Le template `infrastructure/cloudformation/app.yaml` (jamais déployé) propose l'option A.
Ce choix était consigné au point 12 d'ADR-015 ; il relève de ce gate et est déplacé ici.

**Ce que le template fait :** deux sous-réseaux publics, une tâche Fargate avec IP
publique, entrée limitée au port 8080 depuis le groupe de sécurité de l'ALB, ALB en HTTPS
seul sur une plage cliente obligatoire. La sortie Internet est nécessaire (ECR, CloudWatch
Logs, Secrets Manager, Athena, Glue, S3, Bedrock) et passe par l'IP publique de la tâche.
Glue, Step Functions et SageMaker ne sont pas placés dans le VPC.

**Comparaison de coûts.** Ordres de grandeur seulement : prix catalogue publics de
`us-east-1` cités de mémoire, **non vérifiés dans ce dépôt**, pour 730 heures. À refaire
dans AWS Pricing Calculator pour la région de G04 avant toute décision.

| Option | Coût fixe réseau / mois | Coût variable | Sécurité et exploitation |
|---|---:|---|---|
| A — sous-réseaux publics, IP publique sur la tâche | ≈ 3,65 USD (1 IPv4 publique, seulement quand la tâche tourne) | aucun | Le groupe de sécurité est la seule barrière devant la tâche ; rien à exploiter en plus |
| B — sous-réseaux privés + 1 NAT Gateway | ≈ 36,50 USD (32,85 NAT + 3,65 IPv4), dû tant que la stack existe | ≈ 0,045 USD/Go traité | Tâche sans IP publique ; une seule zone pour le NAT (le double pour deux) |
| C — sous-réseaux privés + endpoints VPC | ≈ 51 USD pour 7 endpoints d'interface dans 1 zone, ≈ 102 USD dans 2 zones ; S3 par endpoint passerelle gratuit | ≈ 0,01 USD/Go | Aucune sortie Internet ; liste d'endpoints à maintenir (ecr.api, ecr.dkr, logs, secretsmanager, athena, glue, bedrock-runtime) |

Commun aux trois : ALB ≈ 16,40 USD/mois plus l'usage, et ≈ 7,30 USD pour ses deux IPv4
publiques, dus même avec `DesiredCount` à 0.

**Lecture proposée, non décidée :** pour une démonstration de quelques heures ou jours,
A est l'option la moins chère et la seule sans coût fixe à l'arrêt des tâches. B ou C se
justifient si l'application reste exposée durablement ou traite des données réelles.

**Corrigé le 2026-12-08 (vérifié localement, jamais sur AWS) :**

- Les cibles de `nginx` et de la datasource Grafana sont des variables ; `app.yaml` les
  règle sur `127.0.0.1`, seule adresse commune aux conteneurs d'une tâche Fargate.
- Grafana envoie un jeton à l'API (secret `GrafanaApiTokenSecretArn`) ; le frontend
  demande le sien à l'utilisateur. Vérifié sur la stack locale en mode `required`.
- `AllowedIngressCidr` refuse tout `0.0.0.0/n` et tout préfixe plus large que /8.
- Règle Guard `ecs_service_is_fenced` : groupe de sécurité, load balancer, ECS Exec désactivé.
- Le fournisseur Bedrock est construit quand `FINOPS_MODE=aws-demo` avec jeton obligatoire.

**Reste à régler avant d'approuver l'option A :**

- Un rôle de service CloudFormation est écrit dans `foundation.yaml` (services entiers,
  limités à la région et aux rôles IAM nommés d'après le projet). Jamais essayé : à
  resserrer après un premier déploiement réussi.
- L'accès Athena et la lecture des résultats ML depuis S3 sont écrits et testés sur des
  doubles seulement ; aucune requête n'a tourné sur le service.
- Le mécanisme d'identité (jetons statiques ou OIDC sur l'ALB) reste à choisir.
- Grafana sur AWS : passer par l'API (mêmes formules, mêmes filtres de compte) ou lire
  Athena directement (contourne les deux) ?
- Refaire la comparaison de coûts avec les prix de la région retenue.

## Décision partielle du 2026-12-09 (approuvée par l'utilisateur)

Statut de cette section : **PARTIELLE** ; la stack `app` ne peut pas encore être déployée.

- Option réseau : **A** (sous-réseaux publics, IP publique sur la tâche).
- Plage cliente : l'adresse IP publique du poste de l'utilisateur en `/32`, relevée au moment du déploiement.
- Identité : jetons statiques dans Secrets Manager, comme en local.
- **En attente** : un nom de domaine pour le certificat ACM. L'utilisateur en cherche un.
  Sans domaine, `app.yaml` devra être revu (HTTP restreint à la plage cliente), ce qui
  demandera une nouvelle décision ici.

## Décision du 2026-12-09, complément (approuvée par l'utilisateur)

Statut de cette section : **ACCEPTÉE pour la démonstration `dev`**. Elle lève l'attente
sur le nom de domaine.

- Pas de domaine, donc pas de certificat : l'ALB écoute en **HTTP sur le port 80**,
  ouvert à la seule adresse IP publique du poste de l'utilisateur (`/32`).
- Conséquence acceptée : le jeton d'accès et le mot de passe Grafana circulent en clair
  entre ce poste et l'ALB. À ne pas réutiliser ailleurs ; à remplacer par HTTPS dès qu'un
  domaine existe (il suffit de fournir `CertificateArn`, le template repasse en 443).
- `app.yaml` : `CertificateArn` devient facultatif ; un seul listener, HTTPS si un
  certificat est fourni, HTTP sinon. La règle Guard `listeners_use_https` refuse toujours
  un protocole HTTP écrit en dur et n'accepte que ce choix conditionnel.
- Nouveau paramètre `AsOf` : la date « du jour » de la démonstration, car le jeu de
  données s'arrête en 2025.
- La stack reste en service entre deux démonstrations à la demande de l'utilisateur
  (coût fixe de l'ALB et d'une tâche Fargate, voir ADR-005 pour le plafond).
- **9 décembre 2026, ouverture publique.** À la demande explicite de l'utilisateur, après
  rappel des risques, `AllowedIngressCidr` passe de `/32` à `0.0.0.0/0` pour que
  n'importe qui puisse ouvrir la démonstration. Le template accepte désormais exactement
  `0.0.0.0/0` (les autres `0.0.0.0/n` restent refusés) ; la règle Guard
  `no_world_open_ingress` reste inchangée et refuse toujours une valeur écrite en dur.
  Restent en place : le jeton exigé par l'API (401 sans jeton, vérifié) et la connexion
  Grafana. Risques acceptés : jeton et mot de passe en clair sur des réseaux tiers,
  balayage par des robots. À faire : changer le jeton et le mot de passe Grafana après la
  démonstration, passer en HTTPS dès qu'un domaine existe, ou revenir à un `/32`.

## Approbation et impacts

Avant l'action dépendante, documenter les éléments comparés ci-dessus et obtenir
l'approbation explicite de l'utilisateur ou de l'approbateur désigné.
Consigner date, décision, preuve et impacts. Le repli local permet de poursuivre
le cadrage sans simuler la résolution du gate. G09 reste facultatif.

## Alternatives rejetées

Aucune option encore rejetée par une approbation au titre de ce gate.
Les options contraires à [ADR-001](ADR-001-decisions-validees.md) restent exclues.

## Preuve et documentation

[Plan directeur](../../FINOPS_IMPLEMENTATION_PLAN.md), §3 (G06), §1.3 et batch concerné.
L'[audit B00](../architecture/current-state.md) décrit l'état réel.
Aucune validation expérimentale ou cloud n'est revendiquée.