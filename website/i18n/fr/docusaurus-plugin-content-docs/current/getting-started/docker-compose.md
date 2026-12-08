---
title: Lancer avec Docker Compose
sidebar_position: 2
---

# Lancer avec Docker Compose

Vous pouvez aussi construire et démarrer l'ensemble de la pile avec Docker Compose ([compose.yml](https://github.com/kaitoy/a2flow/blob/master/compose.yml)) :

```bash
echo SYSTEM_DEFAULT_LLM_API_KEY=your_google_api_key_here > .env
docker compose up --build
```

Ouvrez [https://localhost](https://localhost). Le navigateur affiche un avertissement de certificat tant que vous ne faites pas confiance à l'autorité qui l'a émis — voir [HTTPS et certificats](#https). Les données de la base sont conservées dans le volume `pgdata` d'un redémarrage à l'autre.

L'application est servie sur les ports 80 et 443 : aucun autre programme de la machine ne doit les utiliser. Chaque tenant s'ouvre aussi à sa propre adresse, comme `https://acme.localhost`.

## Ce qui démarre {#what-comes-up}

| Conteneur | Rôle |
|---|---|
| **db** | PostgreSQL 18. Tout ce qu'A2Flow enregistre se trouve ici |
| **backend** | L'agent et l'API |
| **worker** | Envoie les [e-mails de notification](../guides/notifications.md#the-delivery-queue) mis en file d'attente par le backend |
| **mcp-proxy** | Exécute les [serveurs MCP](../guides/mcp-servers.md) que vous enregistrez — voir [pourquoi il est séparé](../architecture/mcp-gateway-and-proxy.md#the-sandbox) |
| **caddy** | Le point d'entrée auquel s'adresse votre navigateur. Il sert l'application en HTTPS et transmet les requêtes des écrans au frontend et les requêtes d'API directement au backend — voir [HTTPS et certificats](#https) |
| **frontend** | Les écrans que vous utilisez |
| **openbao** | Uniquement avec `--profile openbao` — voir [Essayer les secrets Vault avec OpenBao](#openbao) |
| **keycloak** | Uniquement avec `--profile keycloak` — voir [Essayer l'authentification unique avec Keycloak](#keycloak) |

Seul Caddy (et, avec leurs profils, l'interface d'OpenBao et Keycloak) est accessible depuis l'extérieur ; les autres conteneurs communiquent entre eux sur le réseau interne de Docker.

Le premier démarrage prend plus de temps que les suivants : les images sont construites, le schéma de la base de données est créé et le proxy MCP attend que le backend lui remette le certificat dont il a besoin avant d'accepter quoi que ce soit.

## HTTPS et certificats {#https}

[Caddy](https://caddyserver.com/) sert l'application à l'adresse de `APP_BASE_URL` — `https://localhost` si elle n'est pas définie —, obtient un certificat pour elle et redirige le HTTP en clair vers HTTPS. Cette adresse rend aussi les cookies de connexion sécurisés, et l'[authentification unique](../guides/single-sign-on.md) en dérive son **URI de redirection** et son **URL ACS**. Pour servir un nom d'hôte public, définissez-le dans `.env` :

```bash
echo APP_BASE_URL=https://a2flow.example.com >> .env
docker compose up --build
```

L'adresse ne doit comporter aucun port : seuls 80 et 443 sont publiés, et Caddy refuse de démarrer sur une adresse qui en comporte un. L'origine du certificat dépend du nom d'hôte :

| `APP_BASE_URL` | Certificat | Avant de commencer |
|---|---|---|
| Un nom d'hôte public, comme `https://a2flow.example.com` | Obtenu auprès de Let's Encrypt et renouvelé automatiquement | Faites pointer le DNS du nom vers cet hôte et rendez les ports 80 et 443 accessibles depuis Internet |
| Non défini (`https://localhost`) | Émis par une autorité de certification que Caddy crée pour lui-même, y compris pour l'adresse de chaque tenant sous `localhost` | Rien, mais le navigateur affiche un avertissement de certificat tant que vous ne faites pas confiance à cette autorité (ci-dessous) |

Pour que le navigateur fasse confiance à `https://localhost`, copiez le certificat racine de l'autorité et ajoutez-le aux certificats racines de confiance de votre système d'exploitation ou de votre navigateur :

```bash
docker compose cp caddy:/data/a2flow-ca/root.crt .
```

Les certificats et l'autorité locale sont conservés dans le volume `caddy-data`. Gardez-le : le supprimer fait émettre de nouveaux certificats, et un certificat racine auquel vous faisiez déjà confiance ne correspond plus.

## Essayer les secrets Vault avec OpenBao {#openbao}

[OpenBao](https://openbao.org/) est un fork open source de Vault auquel A2Flow se connecte exactement comme à HashiCorp Vault. La pile peut en démarrer une instance à côté d'A2Flow, ce qui permet d'essayer les [secrets de type Vault](../guides/secrets.md) sans disposer de votre propre Vault.

```bash
docker compose --profile openbao up --build
```

OpenBao conserve ses données dans le même PostgreSQL qu'A2Flow, elles survivent donc aux redémarrages, et il se descelle tout seul à chaque démarrage. La clé qui sert au descellement se trouve dans le volume `openbao-unseal` : sauvegardez-la avec `pgdata`, car les données sont illisibles sans elle. Cette configuration sert à essayer l'intégration, pas à la production.

### 1. Initialiser OpenBao (premier démarrage uniquement) {#1-initialize-openbao-first-start-only}

```bash
docker compose exec openbao bao operator init -recovery-shares=1 -recovery-threshold=1
```

Notez le **Initial Root Token** affiché : il n'apparaît qu'une seule fois.

### 2. Créer un AppRole pour A2Flow {#2-create-an-approle-for-a2flow}

L'interface ne permet pas de créer un rôle AppRole : cette étape se fait donc en ligne de commande. Remplacez `<root-token>` par le jeton obtenu à l'étape 1 :

```bash
docker compose exec -e BAO_TOKEN=<root-token> openbao sh -c '
  bao secrets enable -path=secret kv-v2
  bao auth enable approle
  printf "path \"secret/data/a2flow/*\" { capabilities = [\"read\"] }" | bao policy write a2flow -
  bao write auth/approle/role/a2flow token_policies=a2flow token_ttl=1h
  bao read -field=role_id auth/approle/role/a2flow/role-id; echo
  bao write -f -field=secret_id auth/approle/role/a2flow/secret-id; echo'
```

Les deux dernières lignes affichent le **role id** et le **secret id**. La stratégie n'autorise A2Flow à lire que les chemins situés sous `a2flow/`.

### 3. Créer un secret dans l'interface d'OpenBao {#3-create-a-secret-in-the-openbao-ui}

1. Ouvrez [http://localhost:8200/ui](http://localhost:8200/ui) et connectez-vous avec la méthode **Token** et le jeton racine. OpenBao ne conserve pas une connexion par jeton racine au rechargement de la page : déplacez-vous donc en cliquant plutôt qu'en saisissant des URL.
2. Ouvrez le moteur **secret/** et choisissez **Create secret**.
3. Saisissez `a2flow/demo` comme chemin, ajoutez les entrées `username` et `password`, puis enregistrez.

### 4. Connecter A2Flow {#4-connect-a2flow}

1. Connectez-vous à A2Flow en tant que `root`. Dans **Paramètres système**, définissez **Adresse du Vault global** sur `http://openbao:8200` et enregistrez.
2. Ouvrez **Tenants**, puis **Default**. Cochez **Connexion au Vault global**, choisissez **AppRole** comme **Méthode d'authentification Vault**, saisissez le role id et le secret id obtenus à l'étape 2, puis enregistrez.
3. Connectez-vous en tant qu'`admin`. Dans **Secrets**, créez un secret de type **HashiCorp Vault** avec `secret` pour **Point de montage Vault** et `a2flow/demo` pour **Chemin Vault**.

Référencez-le comme n'importe quel autre secret, par exemple sous la forme `${secret:<name>/password}` dans une variable d'environnement d'un [serveur MCP](../guides/mcp-servers.md). Partout où vous sélectionnez le secret, ses clés `username` et `password` sont listées : elles sont lues dans OpenBao à ce moment-là, ce qui montre que la connexion fonctionne.

Définissez `OPENBAO_PORT` dans `.env` pour publier l'interface d'OpenBao sur un port de l'hôte autre que 8200. A2Flow lui-même y accède toujours à l'adresse `http://openbao:8200` sur le réseau interne.

## Essayer l'authentification unique avec Keycloak {#keycloak}

[Keycloak](https://www.keycloak.org/) est un fournisseur d'identité open source. La pile peut en démarrer un à côté d'A2Flow, déjà configuré pour lui, ce qui permet d'essayer l'[authentification unique](../guides/single-sign-on.md) sans votre propre IdP.

```bash
docker compose --profile keycloak up --build
```

Keycloak est publié à l'adresse [http://keycloak.localhost:8180](http://keycloak.localhost:8180), et sa console d'administration s'ouvre avec `admin` / `admin` (définissez `KEYCLOAK_ADMIN_PASSWORD` dans `.env` pour changer le mot de passe). Chrome, Edge et Firefox trouvent `keycloak.localhost` d'eux-mêmes ; dans un autre navigateur, ajoutez d'abord la ligne `127.0.0.1 keycloak.localhost` à votre fichier hosts. Keycloak ne conserve rien quand le conteneur est recréé : il repart de la configuration ci-dessous, et les modifications faites dans sa console sont perdues.

Il démarre avec ceci déjà en place :

| Élément | Valeur |
|---|---|
| Realm | `a2flow` |
| URL de l'émetteur | `http://keycloak.localhost:8180/realms/a2flow` |
| ID client | `a2flow` |
| Secret client | `a2flow-dev-secret` |
| URI de redirection | `https://localhost` (ou votre `APP_BASE_URL`) et `https://default.localhost`, chacune suivie du chemin de retour d'A2Flow |
| Claim de groupes | `groups` |
| Utilisateurs | `alice` dans le groupe `a2flow-admins`, `bob` dans le groupe `a2flow-users`. Tous deux ont le mot de passe `password` |

### 1. Connecter A2Flow {#1-connect-a2flow}

1. Connectez-vous à A2Flow en tant que `admin` et ouvrez **Paramètres administrateur** dans la barre latérale d'administration.
2. Dans la section **Authentification unique**, renseignez **URL de l'émetteur**, **ID client** et **Secret client** avec les valeurs du tableau ci-dessus, cochez **Activer l'authentification unique** et enregistrez.
3. Ouvrez **Groupes d'utilisateurs**, ouvrez un groupe — ou créez-en un — qui porte les rôles voulus, saisissez `a2flow-admins` dans **Groupe IdP** et enregistrez.

### 2. Se connecter {#2-sign-in}

1. Déconnectez-vous. Sur l'écran de connexion, saisissez `default` dans **Tenant** et appuyez sur **Se connecter avec SSO**.
2. Sur la page de connexion de Keycloak, connectez-vous en tant que `alice` / `password`. Vous revenez dans A2Flow, connecté en tant qu'Alice, membre du groupe de l'étape 1.
3. Essayez aussi `bob` : son seul groupe, `a2flow-users`, n'est associé à aucun groupe d'utilisateurs, donc la connexion est refusée — jusqu'à ce que vous l'associiez à l'un d'eux.

### Essayer SAML à la place {#keycloak-saml}

Le realm contient aussi une application SAML pour le tenant `default`, qui envoie les mêmes utilisateurs et groupes.

1. Ouvrez [http://keycloak.localhost:8180/realms/a2flow/protocol/saml/descriptor](http://keycloak.localhost:8180/realms/a2flow/protocol/saml/descriptor) et copiez tout le document XML affiché.
2. Dans **Paramètres administrateur** d'A2Flow, choisissez **SAML 2.0** sous **Protocole**, collez le document dans **Métadonnées de l'IdP (XML)**, cochez **Faire confiance aux adresses e-mail de cet IdP** et enregistrez. Laissez **Attribut de groupes** sur `groups`.
3. Déconnectez-vous et connectez-vous comme à l'étape 2 ci-dessus. Les comptes rattachés via OpenID Connect sont rattachés de nouveau par adresse e-mail.
