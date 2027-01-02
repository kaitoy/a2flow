---
title: Référence de configuration
sidebar_position: 2
---

# Référence de configuration

Tous les paramètres ci-dessous sont des variables d'environnement. Le backend les lit dans `backend/.env` ([backend/.env.example](https://github.com/kaitoy/a2flow/blob/master/backend/.env.example) en est le modèle commenté) ; les deux variables du frontend sont lues dans l'environnement du processus du frontend lui-même. Les paramètres du modèle et des clés d'API ont leur propre page, [Configuration du LLM](../getting-started/llm-configuration.md).

## Paramètres du serveur {#server-settings}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `HOST` | `0.0.0.0` | Adresse sur laquelle le backend écoute |
| `PORT` | `8000` | Port sur lequel le backend écoute |
| `RELOAD` | `false` | Rechargement automatique d'uvicorn pour le développement local. Lue uniquement lorsque le backend est démarré avec `python -m backend.main` ; la commande de démarrage de l'image Docker n'en dépend en aucun cas |
| `TIMEZONE` | `UTC` | Nom IANA du fuseau horaire local du déploiement. Il détermine où commence un jour calendaire pour les [métriques d'exploitation](./metrics.md) (les compteurs « du jour » et les tranches quotidiennes de la tendance du délai d'exécution). C'est aussi le fuseau dans lequel l'agent de workflow interprète l'exigence horaire d'une tâche lorsqu'elle n'en nomme aucun. Un nom non reconnu se rabat sur `UTC` au lieu de faire échouer le démarrage : une faute de frappe fausse donc les heures locales sans arrêter l'application |
| `APP_BASE_URL` | — | L'adresse à laquelle les utilisateurs ouvrent ce déploiement dans un navigateur : schéma, hôte et port facultatif, sans chemin, p. ex. `https://a2flow.example.com`. Les e-mails de notification renvoient vers l'adresse du tenant du destinataire sous celle-ci, l'[authentification unique](#single-sign-on) en dérive son **URI de redirection** et son **URL ACS**, et elle fixe les valeurs par défaut de `CORS_ORIGINS` et `SESSION_COOKIE_SECURE`. Toute autre forme empêche le backend de démarrer. Sans elle, les messages partent sans lien de retour et l'authentification unique est indisponible. Chaque tenant peut aussi être ouvert à sa propre adresse sous celle-ci (le nom du tenant, un point, puis l'hôte, p. ex. `acme.a2flow.example.com`), dès qu'un DNS et un certificat TLS couvrent tous les noms sous l'hôte (`*.a2flow.example.com`) — voir [À l'adresse de votre tenant](../guides/single-sign-on.md#tenant-address). Impossible si l'hôte est une adresse IP. Les [liens de vérification](../guides/users-and-groups.md#email-verification) destinés aux utilisateurs enregistrés par un administrateur en dérivent aussi, et aucun n'est envoyé sans elle |

## Paramètres du frontend {#frontend-settings}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `BACKEND_BASE_URL` | `http://localhost:8000` | Destination vers laquelle le frontend transmet `/api/*` lorsqu'aucun proxy inverse ne l'achemine d'abord vers le backend (exécution sans conteneurs), et adresse à laquelle la page de documentation de l'API vérifie la session connectée. Lue une seule fois au démarrage du processus. Dans la pile Docker Compose, il s'agit de l'adresse du backend sur le réseau interne, et non d'une adresse publique |
| `OPENBAO_PORT` | `8200` | Docker Compose uniquement, avec `--profile openbao` : le port de l'hôte sur lequel l'interface d'OpenBao est publiée ; consultez [Essayer les secrets Vault avec OpenBao](../getting-started/docker-compose.md#openbao). A2Flow y accède dans tous les cas par le réseau interne |

## Base de données de l'application {#application-database}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `DB_URL` | `sqlite:///a2flow.db` | URL de la base de données. SQLite (relatif au répertoire de travail) et PostgreSQL sont pris en charge |
| `DB_POOL_SIZE` | `5` | PostgreSQL uniquement. Nombre de connexions que chacun des deux pools de connexions d'un processus backend garde ouvertes. Au moins `1`. Consultez [Pooling de connexions](./scaling.md#connection-pooling) pour savoir comment ce nombre se cumule entre les réplicas |
| `DB_MAX_OVERFLOW` | `10` | PostgreSQL uniquement. Connexions supplémentaires que chaque pool peut ouvrir au-delà de `DB_POOL_SIZE` sous charge, puis refermer une fois le pic passé. Au moins `0` |

Le suffixe du pilote asynchrone (`sqlite+aiosqlite` / `postgresql+asyncpg`) est ajouté automatiquement ; le schéma simple suffit donc :

```env
DB_URL=postgresql://user:password@localhost:5432/a2flow
```

Les changements de schéma sont suivis sous forme de migrations [Alembic](https://alembic.sqlalchemy.org/) versionnées et appliqués automatiquement au démarrage : redéployer l'application suffit donc à mettre le schéma à jour. Exécuter plusieurs réplicas du backend nécessite PostgreSQL ; consultez [Mise à l'échelle horizontale](./scaling.md). Le contenu de chaque table est décrit dans [Base de données](../architecture/database.md).

## Utilisateurs initiaux {#seeded-users}

Au démarrage, le backend crée un **utilisateur système** caché, ainsi que deux comptes réels, chacun créé uniquement au tout premier démarrage qui constate l'absence de l'enregistrement visé :

- Un utilisateur **`root`** initial détenant le rôle **Super administrateur** (consultez [Rôles et autorisations](../concepts/authorization.md)), à l'échelle de la plateforme (`tenantId: null`). Sa création est ignorée dès qu'il existe *au moins un* utilisateur réel (non système) ; elle n'a donc lieu qu'au tout premier démarrage.
- Un tenant **Default** (`slug: default`) et, à l'intérieur, un utilisateur **`admin`** initial détenant le rôle **Administrateur**. Le tenant (d'après son `slug`) et l'utilisateur (d'après son `username` dans ce tenant) sont vérifiés indépendamment : l'un peut donc être recréé sans dupliquer l'autre.

L'**utilisateur système** caché est propriétaire des enregistrements d'amorçage (il ne peut pas se connecter et n'apparaît pas dans la liste des utilisateurs).

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `ROOT_PASSWORD` | générée | Mot de passe de l'utilisateur `root` initial |
| `ROOT_TOTP_SECRET` | — | Secret TOTP Base32 facultatif (au moins 16 octets / 128 bits) qui active et enregistre d'avance la connexion à deux facteurs pour l'utilisateur `root` initial au premier démarrage |
| `ADMIN_PASSWORD` | générée | Mot de passe de l'utilisateur `admin` initial du tenant Default |

Si l'une des variables de mot de passe n'est pas définie (ou est vide), un mot de passe aléatoire est généré à la place et consigné **une seule fois**, au niveau `WARNING`, à la création de l'utilisateur. Il ne peut plus être récupéré une fois cette ligne de journal disparue. Au-delà d'un simple essai en local, définissez explicitement les deux avant le premier démarrage, ou relevez aussitôt les mots de passe générés dans les journaux de démarrage et modifiez-les ensuite depuis la carte **Mot de passe** de la page **Profil**. Contrairement à un mot de passe qu'un administrateur définit pour quelqu'un d'autre, ceux-ci ne doivent pas obligatoirement être changés à la première connexion. Les noms d'utilisateur sont fixés à `root` et `admin`.

`ROOT_TOTP_SECRET` n'est lu qu'à la toute première création de `root`, comme `ROOT_PASSWORD` (les modifications effectuées ensuite dans l'interface ne sont donc pas écrasées au redémarrage, tandis qu'un déploiement qui réinitialise sa base de données redémarre avec la connexion à deux facteurs de `root` active). Il est stocké chiffré, n'est jamais journalisé, et une valeur vide équivaut à une variable non définie. Les espaces, les tirets, les minuscules et le remplissage final `=` sont acceptés ; toute valeur invalide ou trop courte arrête le démarrage plutôt que de laisser `root` sans connexion à deux facteurs. Vous pouvez générer vous-même un secret Base32 ou copier la clé de configuration affichée lors de l'enregistrement d'une application d'authentification dans A2Flow.

## Inscription {#sign-up}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SIGNUP_ENABLED` | `false` | Permet aux visiteurs de créer leur propre tenant depuis l'écran de connexion et d'en devenir l'Administrateur : voir [S'inscrire](../getting-started/sign-up.md). Le lien n'apparaît qu'à l'adresse principale, pas à l'adresse propre d'un tenant |
| `MAX_TENANTS` | — | Nombre maximal de tenants que le déploiement peut contenir (`>= 1`). Appliqué aux [Paramètres système](../guides/system-settings.md#tenant-limit) à chaque démarrage, en écrasant ce qui a été enregistré à l'écran ; laissez la variable non définie ou vide pour le gérer depuis l'écran |

L'inscription envoie à chaque visiteur un lien de confirmation : il faut donc aussi `APP_BASE_URL` (le lien est construit à partir de cette adresse) et l'envoi d'e-mails activé avec **Envoyer les notifications par e-mail** dans les [Paramètres système](../guides/system-settings.md) ou avec les variables d'[e-mail de notification](#notification-email). Tant que ces trois conditions ne sont pas réunies, l'écran de connexion ne propose pas l'inscription.

Toute personne qui atteint le déploiement et reçoit des e-mails peut alors créer des tenants. Une adresse reçoit au plus un e-mail de confirmation par minute, ce qui empêche d'utiliser le formulaire pour inonder la boîte de quelqu'un d'autre, mais la seule autre limite est le **Nombre maximal de Tenants** des [paramètres système](../guides/system-settings.md#tenant-limit). Il est vide par défaut, ce qui signifie aucune limite : fixez-en un avant d'activer l'inscription là où un nombre illimité de tenants poserait problème.

### CAPTCHA {#captcha}

Ces variables configurent les mêmes champs de CAPTCHA d'inscription que ceux modifiés dans les [Paramètres système](../guides/system-settings.md#captcha).

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `CAPTCHA_PROVIDER` | `none` | Fournisseur CAPTCHA facultatif pour l'inscription : `none`, `turnstile`, `hcaptcha` ou `recaptcha_enterprise`. Appliqué à chaque démarrage en écrasant ce qui a été enregistré à l'écran ; laissez la variable non définie ou vide pour le gérer depuis l'écran |
| `CAPTCHA_SITE_KEY` | — | Clé de site publique affichée dans le widget de la page d'inscription |
| `CAPTCHA_SECRET_KEY` | — | Clé secrète du fournisseur, ou clé d'API Google Cloud pour `recaptcha_enterprise`. Stockée chiffrée, jamais journalisée et jamais renvoyée par une réponse d'API |
| `CAPTCHA_PROJECT_ID` | — | ID du projet Google Cloud propriétaire de la clé de site. Requis lorsque `CAPTCHA_PROVIDER` vaut `recaptcha_enterprise` |
| `CAPTCHA_RECAPTCHA_MODE` | `checkbox` | Type de clé pour `recaptcha_enterprise` : `checkbox` ou `score` |
| `CAPTCHA_MIN_SCORE` | `0.5` | Score minimal (`0.0` à `1.0`) requis pour réussir la vérification lorsque `CAPTCHA_RECAPTCHA_MODE` vaut `score` |

- **Réappliquées à chaque démarrage** en un seul groupe dans les Paramètres système. Une variable définie écrase ce qu'un administrateur a enregistré à l'écran : renouveler une clé consiste donc à la modifier puis à redémarrer. Une variable non définie ou vide laisse sa valeur stockée intacte.
- **Une valeur mal formée ou une combinaison incomplète est consignée sous forme d'avertissement et ignorée**, laissant les paramètres CAPTCHA stockés inchangés tandis que l'application démarre quand même. Les valeurs — y compris les clés — ne sont jamais journalisées.
- **Derrière un proxy inverse**, indiquez l'adresse du proxy dans `FORWARDED_ALLOW_IPS` (par défaut, seul `127.0.0.1` est approuvé) afin qu'A2Flow voie l'adresse IP publique du visiteur et puisse la transmettre au fournisseur CAPTCHA pour l'évaluation des risques.

## Données de démonstration {#demo-data}

Un administrateur charge les [données de démonstration](../getting-started/demo-data.md) dans son tenant depuis **Paramètres administrateur**. Ces variables remplissent leurs secrets lorsqu'elles sont chargées dans le tenant **Default** ; tout autre tenant reçoit une valeur de remplacement `REPLACE_ME` dans chacun, si bien que les identifiants propres au déploiement n'atteignent jamais un autre tenant. Toutes sont facultatives : une variable non définie donne aussi une valeur de remplacement, que l'administrateur du tenant remplace sur la page **Secrets**.

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `DEMO_AWS_ACCESS_KEY_ID` | — | ID de clé d'accès AWS stocké dans le secret `demo-aws-credentials` |
| `DEMO_AWS_SECRET_ACCESS_KEY` | — | La clé d'accès secrète correspondante |
| `DEMO_GCP_CREDENTIALS_JSON` | — | Identifiant Google Cloud au format JSON, sur une seule ligne, stocké dans le secret `demo-gcp-credentials` |
| `DEMO_AZURE_TENANT_ID` | — | ID de tenant Microsoft Entra du principal de service stocké dans le secret `demo-azure-credentials` |
| `DEMO_AZURE_CLIENT_ID` | — | ID client de ce principal de service |
| `DEMO_AZURE_CLIENT_SECRET` | — | Secret client de ce principal de service |

Une valeur définie après le chargement des données de démonstration ne modifie pas le secret enregistré ; modifiez-le sur la page **Secrets**, ou effacez les données de démonstration puis chargez-les de nouveau. Ce dont chaque identifiant a besoin figure sur la page [Données de démonstration](../getting-started/demo-data.md#loading-it).

## Durée de vie des sessions {#session-lifetime}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SESSION_IDLE_TIMEOUT_SECONDS` | `28800` (8 heures) | Délai d'inactivité glissant. Les requêtes authentifiées actualisent l'heure de dernière activité de la session, au plus une fois toutes les 5 minutes (ou selon un intervalle égal à la moitié de cette valeur, s'il est plus court) ; une session peut donc se terminer jusqu'à cette durée plus tôt. Une session inactive plus longtemps que ce délai est rejetée et supprimée |
| `SESSION_COOKIE_SECURE` | `true` si `APP_BASE_URL` commence par `https://`, sinon `false` | Marque les cookies de session et CSRF comme `Secure` (HTTPS uniquement). Ne la définissez que pour remplacer cette valeur par défaut |

Les cookies eux-mêmes sont des cookies de session (sans `Max-Age` ni `Expires`) ; ils sont donc aussi effacés à la fermeture du navigateur. Seule exception : le cookie d'un navigateur qu'un utilisateur a choisi de [mémoriser](../guides/users-and-groups.md#remembering-a-device), qui dure 30 jours ; `SESSION_COOKIE_SECURE` s'y applique aussi. Le navigateur atteint le backend sur la même origine que le frontend (`/api/*` y est acheminé selon le chemin, soit par le proxy inverse, soit par le frontend lui-même) : les cookies sont donc de première partie et `SameSite=Lax` s'applique sans difficulté.

## CORS {#cors}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `CORS_ORIGINS` | `APP_BASE_URL`, ou `http://localhost:3000` sans elle | Liste, séparée par des virgules, des origines autorisées à appeler l'API du backend |

Ajoutez chaque origine depuis laquelle le frontend est servi :

```env
CORS_ORIGINS=https://app.example.com,http://localhost:3000
```

`*` est rejeté au démarrage : `allow_credentials=True` est toujours activé, et l'associer à une origine générique n'est pas valide selon la spécification CORS.

## Authentification unique {#single-sign-on}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `OIDC_ALLOWED_PRIVATE_HOSTS` | vide | Noms d'hôte séparés par des virgules, comme `keycloak.internal,localhost`, que l'URL de l'émetteur de l'[authentification unique](../guides/single-sign-on.md) d'un tenant peut avoir même s'ils se résolvent vers une adresse privée, pour un fournisseur d'identité interne. Tout autre émetteur doit se résoudre vers une adresse publique. OpenID Connect uniquement : avec SAML, A2Flow ne contacte jamais le fournisseur d'identité |

L'authentification unique dépend aussi de l'URL de base du déploiement, `APP_BASE_URL` (voir [Paramètres du serveur](#server-settings)). Sans elle, l'authentification unique est indisponible et **Paramètres administrateur** affiche un avertissement à la place de l'**URI de redirection** ou de l'**URL ACS**. Deux exigences :

- **L'URL de base se limite à l'origine** — schéma, hôte et port facultatif, comme `https://a2flow.example.com`, sans chemin. Le backend refuse de démarrer avec toute autre valeur.
- **Le backend doit voir l'origine publique.** Derrière un proxy inverse, faites conserver au proxy l'en-tête `Host` d'origine lorsqu'il transmet une requête et faites-lui définir `X-Forwarded-Proto` avec le schéma d'origine, puis faites approuver le proxy par le backend en indiquant son adresse dans `FORWARDED_ALLOW_IPS` (par défaut, seul `127.0.0.1` est approuvé). Sinon, chaque connexion SSO prend une redirection de plus.

## Magasin de compétences d'agent {#agent-skill-store}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SKILLS_DIR` | `backend/.skills` | Racine du magasin dans lequel les dépôts de compétences d'agent sont clonés superficiellement. Sous `docker compose`, il s'agit de `/var/lib/a2flow/skills`, porté par le volume nommé `skills` |
| `SKILLS_PRUNE_GRACE_SECONDS` | `3600` | Durée pendant laquelle le répertoire d'une révision est conservé, qu'il soit référencé ou non. Une récupération supprime les révisions auxquelles aucune exécution n'est liée, et ce délai de grâce couvre l'intervalle entre le moment où une exécution lit la révision actuelle et celui où elle insère la ligne qui la nomme |
| `SKILLS_CLONE_TIMEOUT_SECONDS` | `120` | Limite la durée de chaque requête HTTP d'un clonage. Sans elle, un dépôt distant qui ne répond plus bloque le clonage indéfiniment et laisse la compétence à l'état `Clonage` |

Le magasin contient un répertoire immuable par révision, et une révision n'est plus jamais modifiée une fois publiée ; une récupération ne perturbe donc jamais un agent en train d'en charger une existante :

```
$SKILLS_DIR/<agent_skill_id>/<commit_sha>/
```

Il s'agit d'un **état durable, et non d'un cache** : une exécution reste liée à la révision avec laquelle elle a démarré. Effacer le répertoire empêche donc les exécutions existantes de charger leur compétence (HTTP 409 `SKILL_NOT_READY`) jusqu'à ce qu'un administrateur récupère à nouveau la compétence, et cette récupération rapporte le head actuel du dépôt, et non la révision figée. Sauvegardez-le ([Sauvegarde et restauration](./backup.md)) et donnez le même répertoire à chaque réplica du backend ([Mise à l'échelle horizontale](./scaling.md)).

## Bases de connaissances {#knowledge-bases}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `KNOWLEDGE_SOURCE_MAX_BYTES` | `20971520` (20 Mio) | Taille maximale d'un document importé dans une [base de connaissances](../guides/knowledge-bases.md) et d'une page web récupérée pour celle-ci. Un import plus volumineux est refusé dès qu'il dépasse cette limite. Le même nombre plafonne, en caractères, le texte issu de la conversion d'une source ; une source dont le texte dépasse cette longueur échoue |
| `KNOWLEDGE_INGEST_CHUNK_CHARS` | `40000` | Nombre de caractères d'une source que le LLM lit à la fois. Une source plus longue est lue par parties successives. Réduisez cette valeur pour un modèle à petite fenêtre de contexte |
| `KNOWLEDGE_FETCH_TIMEOUT_SECONDS` | `30` | Durée que peut prendre, par requête, la récupération d'une source de type page web |

Les sources et les pages sont stockées dans la base de données, comme les fichiers de session, et ne nécessitent donc aucun volume dédié. La lecture d'une source appelle le LLM configuré pour les agents ([Configuration du LLM](../getting-started/llm-configuration.md)), plusieurs fois pour un document volumineux.

## Fichiers de session {#session-files}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SESSION_FILE_MAX_BYTES` | `20971520` (20 Mio) | Taille maximale d'un fichier joint à une [session du workflow](../guides/workflow-executions.md#files-in-the-session). Un import est refusé dès qu'il dépasse cette limite ; un corps plus volumineux n'est donc jamais conservé en entier |
| `SESSION_FILES_MAX_TOTAL_BYTES` | `209715200` (200 Mio) | Taille cumulée de tout ce que contient une session. Les fichiers ne sont supprimés qu'à la suppression de leur exécution ; c'est donc cette valeur qui borne une session de longue durée |

Les fichiers de session sont stockés dans la base de données et non sur le disque : ils ne nécessitent ni répertoire dédié, ni volume partagé entre réplicas, ni autre étape de sauvegarde que celle de la base de données ([Sauvegarde et restauration](./backup.md)). Relever ces limites augmente la part de la base de données qu'une exécution peut occuper, ainsi que la mémoire consommée par un seul import ou téléchargement, car les octets sont lus en entier.

## Gestion des secrets {#secret-management}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SECRET_ENCRYPTION_KEY` | — | La clé maître. Elle chiffre la clé de données propre à chaque tenant, qui chiffre à son tour les [secrets](../guides/secrets.md) `local` et les identifiants enregistrés de ce tenant (voir [Stockage des secrets](../architecture/secrets.md#local-secrets)) |
| `SECRET_KEY_FILE` | `.secret_key` | Chemin du fichier de clé sur le disque, à côté du fichier de base de données SQLite. Sous `docker compose`, il s'agit de `/var/lib/a2flow/secret-key/.secret_key`, porté par le volume nommé `secret-key` que partagent le backend et le worker d'e-mails |
| `SECRET_ENCRYPTION_KEY_FALLBACKS` | — | Anciennes clés maîtres, séparées par des virgules. Utilisées uniquement pour déchiffrer, pendant une [rotation](#rotating-the-master-key) |

La clé de chiffrement est déterminée à la première utilisation, dans cet ordre :

1. `SECRET_ENCRYPTION_KEY`, qui doit être une clé Fernet valide.
2. Le fichier de clé indiqué par `SECRET_KEY_FILE`.
3. À défaut, une clé est générée et enregistrée dans ce fichier, et un WARNING est consigné.

**Sauvegardez la clé.** Sa perte rend indéchiffrable la clé de données de chaque tenant, et avec elles tous les secrets locaux et identifiants stockés. Cette même clé protège la clé de signature de la [CA d'approbation](../architecture/approvals.md).

Il n'existe aucune variable d'environnement pour HashiCorp Vault : le Vault propre à un tenant est défini par son administrateur dans [Paramètres administrateur](../guides/users-and-groups.md#tenant-vault), l'adresse du Vault global par un super administrateur dans [Paramètres système](../guides/system-settings.md#global-vault), et l'[identifiant de chaque tenant pour ce Vault](../guides/users-and-groups.md#global-vault-credential) sur la page du tenant. L'adresse du Vault propre à un tenant subit les mêmes contrôles SSRF que les autres URL fournies par les utilisateurs et doit donc être publique. L'adresse du Vault global en est exemptée, car seul un super administrateur peut la définir et un Vault se trouve généralement sur une adresse privée.

### Faire tourner la clé maître {#rotating-the-master-key}

1. Générez une nouvelle clé avec `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
2. Faites-en la clé maître (définissez-la comme `SECRET_ENCRYPTION_KEY`, ou écrivez-la dans le fichier de clé) et placez l'ancienne clé dans `SECRET_ENCRYPTION_KEY_FALLBACKS`. Définissez les deux sur le backend et sur le worker d'e-mail.
3. Redémarrez. Au démarrage, le backend rechiffre tout avec la nouvelle clé et journalise un WARNING indiquant le nombre de valeurs rechiffrées. Jusque-là, les valeurs encore chiffrées avec l'ancienne clé restent déchiffrables : rien ne cesse de fonctionner en cours de route.
4. Une fois que toutes les répliques tournent avec la nouvelle clé, retirez `SECRET_ENCRYPTION_KEY_FALLBACKS` et redémarrez de nouveau.

Sauvegardez la nouvelle clé, et conservez l'ancienne tant que vous conservez des sauvegardes de la base de données antérieures à la rotation : elles en ont toujours besoin. Une rotation prend quelques secondes quel que soit le nombre de secrets, car les clés de données des tenants ne changent pas ; seul leur chiffrement change.

## Outils MCP et approbations {#mcp-tools-and-approvals}

Chaque appel d'outil MCP doit présenter un certificat X.509 de courte durée émis pour la tâche qui l'effectue, accordé lorsque l'[approbation](../guides/approvals.md#human-approval) de la tâche l'est, ou lorsque démarre une tâche pour laquelle aucune approbation n'a été demandée. La racine de signature est générée à la première utilisation et stockée chiffrée avec la clé maître ci-dessus : il n'y a donc rien à configurer ici pour que la fonctionnalité marche.

| Variable | Valeur par défaut | Ce qu'elle borne |
|---|---|---|
| `MCP_TOOL_CERT_TTL_SECONDS` | `3600` | Durée de validité du certificat d'une tâche, c'est-à-dire la fenêtre pendant laquelle elle peut appeler ses outils |
| `MCP_TOOL_CERT_SIGNATURE_WINDOW_SECONDS` | `60` | Tolérance de décalage d'horloge pour la signature de preuve de possession qui accompagne chaque appel relayé |
| `MCP_CA_COMMON_NAME` / `MCP_CA_VALIDITY_DAYS` | `A2Flow MCP Approval CA` / `3650` | Sujet et durée de vie de la racine générée. Lues uniquement lors de la première génération de la racine ; les modifier ensuite n'a aucun effet sur une racine existante |
| `MCP_REGISTRY_URL` | `https://registry.modelcontextprotocol.io` | URL de base du registre dans lequel cherche la boîte de dialogue [Parcourir le registre](../guides/mcp-servers.md#registering-from-the-mcp-registry) |
| `MCP_ELICITATION_TIMEOUT_SECONDS` | `900` | Durée pendant laquelle un appel d'outil attend que l'initiateur de l'exécution réponde à la [confirmation](../guides/workflow-executions.md#mcp-server-confirmations) d'un serveur MCP avant que la question n'expire. L'initiateur vient de reprendre la tâche : cette limite ne concerne donc qu'une question laissée sans suite |
| `AGENT_TURN_TIMEOUT_SECONDS` | `3600` | Durée maximale d'un tour d'agent dans une exécution, attente comprise. Gardez-la bien au-dessus de `MCP_ELICITATION_TIMEOUT_SECONDS`, car un tour dont l'appel d'outil attend une personne reste en cours |

## Proxy MCP {#mcp-sandbox}

Un serveur MCP enregistré n'est pas du code d'A2Flow : il s'exécute donc [à un autre endroit](../architecture/mcp-gateway-and-proxy.md#the-sandbox) que l'agent et ses secrets. Le déploiement Docker Compose met tout cela en place ; un déploiement qui assemble lui-même ses conteneurs le configure ici.

Si ces variables ne sont pas définies, comme lors d'une simple exécution locale, l'agent atteint lui-même les serveurs MCP, dans son propre processus. C'est pratique pour le développement, mais ce n'est pas souhaitable dans un environnement où n'importe qui peut enregistrer un serveur.

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `MCP_PROXY_URL` | non définie | Emplacement du proxy. C'est sa définition qui fait sortir les serveurs MCP du processus de l'agent |
| `MCP_PROXY_SERVER_NAME` / `MCP_PROXY_PORT` | `mcp-proxy` / `8443` | Nom par lequel le proxy est atteint et port sur lequel il écoute. Le nom fait partie de son certificat : les deux extrémités doivent donc s'accorder |
| `MCP_PROXY_TLS_DIR` | un répertoire à côté de l'application | Emplacement où l'agent publie ce dont le proxy a besoin pour s'identifier. Le proxy lit le même répertoire, en lecture seule |
| `MCP_BACKEND_TLS_DIR` | un répertoire à côté de l'application | Emplacement où l'agent conserve sa *propre* clé. Volontairement distinct du répertoire ci-dessus : rien de ce qui s'exécute dans le proxy ne doit pouvoir la lire |
| `MCP_TRANSPORT_CERT_VALIDITY_DAYS` | `365` | Durée de vie de ces éléments. Ils sont réémis automatiquement lorsqu'il reste moins de 30 jours et ne demandent donc aucune attention |
| `MCP_SANDBOX_DIR` | non définie | Emplacement du répertoire personnel de chaque tenant pour les [lancements de serveurs en bac à sable](../architecture/mcp-gateway-and-proxy.md#per-launch-sandbox) : les paquets téléchargés par les serveurs d'un tenant y sont conservés, à raison d'un répertoire par tenant. Si elle est définie, chaque serveur démarré localement s'exécute dans son propre bac à sable ; le proxy refuse de démarrer sans elle. Elle n'est pas définie lors d'une simple exécution locale, où les serveurs démarrent sans bac à sable |

## LLM {#llm}

Le LLM par défaut du système — le modèle sur lequel s'exécutent les agents de tous les tenants, et la clé avec laquelle on l'atteint — se modifie sur l'écran [Paramètres système](../guides/system-settings.md#llm). Ces deux variables permettent aussi de le définir depuis l'environnement, comme les paramètres d'e-mail ci-dessous. La configuration d'un fournisseur est décrite dans [Configuration du LLM](../getting-started/llm-configuration.md).

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SYSTEM_DEFAULT_LLM_MODEL` | — | Un nom de modèle Gemini ou, pour tout autre fournisseur, `litellm:<fournisseur>/<modèle>`. Si ni cette variable ni l'écran n'en définissent un, le modèle par défaut intégré `gemini-helium` est utilisé |
| `SYSTEM_DEFAULT_LLM_API_KEY` | — | La clé d'API de ce fournisseur. Stockée chiffrée, jamais écrite dans les journaux et jamais renvoyée par une réponse de l'API |
| `DEFAULT_TENANT_LLM_MODE` | — | Mode LLM initial pour les nouveaux tenants : `system_default`, `super_admin` ou `tenant_admin`. Appliqué aux [Paramètres système](../guides/system-settings.md#llm) à chaque démarrage ; laissez la variable non définie ou vide pour le gérer depuis l'écran |

Comme les paramètres d'e-mail ci-dessous, celles-ci sont **réappliquées à chaque démarrage** :

- **Appliquées au démarrage du backend**, dans Paramètres système. Une variable définie écrase ce qu'un admin a enregistré sur l'écran : la modifier puis redémarrer est donc la façon de renouveler la clé. Une variable non définie ou vide laisse son champ tel quel, géré depuis l'écran.
- **Une valeur mal formée est journalisée comme avertissement et ignorée**, par exemple un nom de modèle de plus de 200 caractères. Les paramètres d'e-mail sont tout de même appliqués, et l'application démarre.
- **Si elles ne sont pas définies, la variable propre au fournisseur est lue comme avant** (`GOOGLE_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` ou `AWS_BEARER_TOKEN_BEDROCK`) tant qu'aucune clé n'est stockée. C'est aussi ainsi que l'on fournit des identifiants qui ne sont pas une clé unique, comme ceux de Vertex AI.

## E-mails de notification {#notification-email}

Ce sont les mêmes valeurs que celles modifiées dans l'interface d'administration sous [Paramètres système](../guides/system-settings.md). Elles peuvent être définies depuis l'environnement, de sorte qu'un déploiement puisse embarquer sa configuration de messagerie au lieu d'en faire une étape manuelle.

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SMTP_ENABLED` | `false` | Interrupteur général de l'envoi d'e-mails. Doit valoir explicitement `true` ; il n'est jamais déduit de la définition des autres variables |
| `SMTP_HOST` / `SMTP_PORT` | — / `587` | Relais auquel remettre les messages. Un simple nom d'hôte interne convient ici : il est transmis au client SMTP et non récupéré comme une URL |
| `SMTP_SECURITY` | `starttls` | `none`, `starttls` ou `ssl` |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | — | Identifiants SMTP AUTH. Le mot de passe n'est jamais stocké que sous forme chiffrée, n'est jamais journalisé et n'est renvoyé par aucune réponse d'API |
| `SMTP_FROM_EMAIL` / `SMTP_FROM_NAME` | — | Adresse de l'expéditeur, requise dès que l'envoi est activé, et nom d'affichage facultatif qui l'accompagne |

Contrairement à tout le reste de cette page, ces valeurs ne sont pas relues à chaque utilisation : elles sont écrites dans l'unique enregistrement de paramètres. Elles obéissent donc à leurs propres règles :

- **Elles sont réappliquées à chaque démarrage**, et pas seulement au premier : changer le mot de passe d'un relais revient donc à redéployer.
- **Seules les variables effectivement définies sont écrites** : en laisser une non définie préserve la valeur stockée, y compris ce qu'un administrateur a configuré manuellement dans l'interface.
- **Une valeur mal formée est consignée sous forme d'avertissement et entièrement ignorée.** Un port incorrect, une adresse non valide ou `SMTP_ENABLED=true` sans hôte laissent la configuration stockée intacte ; l'application démarre quand même.

Comme l'indicateur d'activation est distinct, l'hôte et les identifiants d'un relais peuvent être préparés lors d'un déploiement, et l'envoi activé lors d'un déploiement ultérieur.

## File d'envoi des e-mails {#outgoing-email-queue}

Voici les réglages de la file qui se vide vers le relais ; consultez [La file d'envoi](../guides/notifications.md#the-delivery-queue) pour son comportement. Aucun n'a besoin d'être défini pour un déploiement normal.

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `EMAIL_WORKER_IN_PROCESS` | `true` | Indique si le processus d'API exécute aussi le worker qui vide la file, de sorte que `uvicorn main:app` envoie à lui seul les e-mails. Définissez-la sur `false` lorsque vous exécutez un processus worker dédié ; consultez [Organisation des processus](./deployment.md#process-layout). Laisser les deux actifs est sans danger, mais sans intérêt : un verrou consultatif élit exactement un expéditeur dans tout le déploiement |
| `EMAIL_SEND_RATE_PER_SECOND` | `5.0` | Messages par seconde remis au relais ; le worker marque une pause de `1 / rate` avant chaque envoi. Réduisez cette valeur pour rester sous la limite d'un relais plus strict |
| `EMAIL_QUEUE_BATCH_SIZE` / `EMAIL_QUEUE_POLL_INTERVAL_SECONDS` | `20` / `5.0` | Nombre de messages pris en charge par une passe, et durée de sommeil du worker lorsque la file est vide. L'intervalle d'interrogation est le délai d'envoi minimal d'une notification produite pendant que le worker dort |
| `EMAIL_MAX_ATTEMPTS` | `9` | Nombre de tentatives d'envoi avant qu'un message ne devienne une lettre morte. Le délai entre tentatives passe par 15 s, 30 s, 1 min, 2 min et ainsi de suite, plafonné à une heure : la valeur par défaut permet donc de tenir environ une heure d'indisponibilité du relais. Un échec que le relais signale comme définitif est abandonné dès la première tentative, quelle que soit cette valeur |
| `EMAIL_SENT_RETENTION_DAYS` | `30` | Durée de conservation des messages envoyés avant que le worker ne les purge. Ils constituent un historique de ce qui est parti, et non un état de la file. Les lettres mortes ne sont jamais purgées |

## Agent {#agent}

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `EXECUTION_MAX_PARALLEL_SESSIONS` | `4` | Nombre maximal de sessions dans lesquelles une exécution travaille en même temps : sa session principale, plus les sessions de branche créées lorsque son graphe de tâches se ramifie. Une fois la limite atteinte, une tâche prête attend sa session au lieu d'en créer une autre. `1` désactive la création de sessions de branche. Au moins `1` |
| `ROLE_DESCRIPTION` | Une description générique d'assistant | Texte de rôle autour duquel est construit le prompt système de l'agent, avec les règles du workflow et le schéma d'interface |
| `SESSION_RUNNER_CONCURRENCY` | `4` | Nombre de tours qu'un réplica exécute en même temps pour le compte d'une exécution : lancements et reprises après la décision d'une approbation. Chacun est une conversation active avec le modèle : cette valeur borne donc les appels au modèle d'un réplica pour les exécutions que personne ne suit. Au moins `1` |
