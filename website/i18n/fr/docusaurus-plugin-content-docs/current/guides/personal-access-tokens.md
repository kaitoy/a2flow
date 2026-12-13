---
title: Personal Access Tokens (PAT)
sidebar_position: 4
---

# Personal Access Tokens (PAT)

Un **Personal Access Token (PAT)** permet à un programme — un job de CI, un script, un autre système — d'appeler l'API d'A2Flow au nom d'un utilisateur, sans se connecter. Le programme envoie le jeton dans l'en-tête `X-A2FLOW-ACCESS-TOKEN` de chaque requête. L'API elle-même est décrite sous **Documentation de l'API**, en bas de la barre latérale d'administration.

## Ce qu'un jeton peut faire {#what-a-token-may-do}

Une requête faite avec un jeton n'aboutit que si ces trois vérifications l'autorisent toutes :

| Vérification | Décidée par |
|---|---|
| **Portées** | Le jeton. Pour chaque ressource, **Aucun**, **Lecture** ou **Écriture**. **Écriture** inclut **Lecture** ; une ressource laissée sur **Aucun** est refusée. |
| **Rôles** | L'utilisateur du jeton, par ses propres rôles et ceux de ses groupes — voir [Rôles et autorisations](../concepts/authorization.md). Un jeton ne fait jamais plus que ce que son utilisateur pourrait faire. |
| **Étiquettes de contrôle d'accès** | Les groupes de l'utilisateur du jeton. Un enregistrement portant une [étiquette de contrôle d'accès](./tags.md#access-control-tags) que les groupes de l'utilisateur n'ont pas est introuvable. |

```mermaid
flowchart LR
  R[Requête avec un jeton] --> S{Dans les portées du jeton ?}
  S -- non --> X[Refusée]
  S -- oui --> U{Autorisée par les rôles de l'utilisateur ?}
  U -- non --> X
  U -- oui --> T[S'exécute en tant que l'utilisateur,<br/>avec ce que les étiquettes de ses groupes laissent voir]
```

**Lecture** couvre les requêtes qui ne font que récupérer des données ; **Écriture** couvre tout le reste. Quelques consultations sont envoyées comme une modification plutôt qu'une récupération et demandent donc **Écriture** — la résolution des noms d'utilisateur, par exemple. Un jeton ne peut jamais gérer de jetons, ni ouvrir le profil, la connexion ou l'emprunt d'identité de son utilisateur : cela reste réservé à un navigateur connecté.

Tout ce que le jeton crée ou modifie est enregistré comme fait par son utilisateur.

## Qui émet des jetons {#who-issues-tokens}

| Qui | Où | Les jetons de qui |
|---|---|---|
| Un Administrateur | La section **Personal Access Tokens (PAT)** de la page de détail d'un utilisateur, sous **Utilisateurs** | N'importe quel utilisateur du tenant sauf un autre Administrateur, à qui seul un Super administrateur peut émettre un jeton : un jeton agit en tant que son utilisateur, c'est donc la même règle que l'[emprunt d'identité](../concepts/impersonation.md) |
| Un Administrateur | **Personal Access Tokens** dans la barre latérale d'administration | Liste et révoque tous les jetons du tenant |
| Tout utilisateur | La carte **Personal Access Tokens (PAT)** de **Profil** | Les siens — l'émission seulement tant que le tenant [l'autorise](#letting-members-issue-their-own) |

Un utilisateur qui doit encore changer un mot de passe défini par un administrateur peut lui aussi émettre et utiliser des jetons.

## Émettre un jeton {#issuing-a-token}

1. Ouvrez la page de détail de l'utilisateur sous **Utilisateurs**, ou **Profil** pour votre propre jeton.
2. Dans la section **Personal Access Tokens (PAT)**, cliquez sur **Émettre un jeton**.
3. Remplissez la boîte de dialogue :

   | Champ | Remarques |
   |---|---|
   | **Nom** | À quoi sert le jeton, par exemple le job qui l'utilise. |
   | **Expire le** | Le dernier jour où le jeton fonctionne. Cochez **Sans expiration** pour un jeton qui n'expire jamais. |
   | **Portées** | Une ligne par ressource, nommée comme dans l'API : choisissez **Aucun**, **Lecture** ou **Écriture**. Au moins une doit être accordée. |

4. Cliquez sur **Émettre un jeton**.
5. Copiez le jeton depuis la boîte de dialogue qui s'ouvre. **Il n'est affiché que cette fois et plus jamais.** S'il est perdu, révoquez-le et émettez-en un nouveau.

Tous les jetons commencent par `a2fpat_`. La liste montre ce préfixe et quelques caractères de plus, pour distinguer les jetons sans le jeton lui-même, ainsi que la date d'expiration et la dernière utilisation de chacun.

## Révoquer un jeton {#revoking-a-token}

Cliquez sur **Révoquer** (✕) sur la ligne du jeton et confirmez. Les programmes qui l'utilisent cessent aussitôt de fonctionner.

Un jeton cesse aussi de fonctionner quand :

- il atteint sa date d'expiration ;
- son utilisateur est désactivé — il refonctionne si l'utilisateur est réactivé ;
- son utilisateur est supprimé — le jeton est supprimé avec lui ;
- son tenant est désactivé.

## Laisser les membres émettre les leurs {#letting-members-issue-their-own}

Par défaut, seul un administrateur émet des jetons. Pour que chaque membre du tenant puisse émettre des jetons pour lui-même depuis **Profil** :

1. Ouvrez **Paramètres administrateur** dans la barre latérale d'administration (le rôle Administrateur est requis).
2. Cochez **Autoriser les membres à émettre leurs propres Personal Access Tokens (PAT)** et enregistrez.

Un Super administrateur trouve la même case sur la page de détail d'un tenant, sous **Tenants**. La décocher n'arrête que les nouveaux jetons : ceux que les membres ont déjà émis fonctionnent jusqu'à leur expiration ou leur révocation.

:::caution

Un jeton s'authentifie sans mot de passe ni code d'[authentification à deux facteurs](./users-and-groups.md#two-factor-authentication). Ne lui donnez que les portées dont le programme a besoin et une date d'expiration, et conservez-le dans un coffre à secrets plutôt que dans le code.

:::

## Comptes de service {#service-accounts}

Un **compte de service** est un utilisateur qui ne peut pas du tout se connecter et n'agit que par des jetons — un bon propriétaire pour le jeton d'un programme, puisqu'il n'est pas lié à une personne susceptible de partir.

1. Ouvrez **Utilisateurs** et cliquez sur **+ Ajouter un utilisateur**.
2. Cochez **Compte de service**. Le champ **Mot de passe** disparaît.
3. Remplissez le reste et donnez au compte les rôles dont le programme a besoin, directement ou par des [groupes d'utilisateurs](./users-and-groups.md#user-groups).
4. Enregistrez, puis émettez un jeton depuis la page de détail du compte.

Un compte de service n'a ni mot de passe ni authentification à deux facteurs, ne peut pas être Super administrateur et porte un badge **Compte de service** sur sa page de détail. Le fait qu'un compte soit un compte de service se décide à sa création et ne peut plus changer. L'authentification unique ne relie jamais une personne à un compte de service, même avec la même adresse e-mail.
