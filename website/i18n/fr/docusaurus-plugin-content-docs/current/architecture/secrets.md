---
title: Stockage des secrets
sidebar_position: 8
---

# Stockage des secrets

Un [secret](../guides/secrets.md) est un ensemble nommé d'entrées clé/valeur, et chaque référence désigne exactement une entrée : `${secret:name/key}` dans les en-têtes ou l'environnement d'un serveur MCP, un nom et une clé pour une compétence d'agent, pour le secret client de l'authentification unique d'un tenant ou pour sa clé d'API du LLM. Les références sont conservées par nom et **résolues uniquement au moment de leur utilisation** : rien de ce qui a besoin d'un identifiant n'en stocke jamais.

![Organigramme montrant une référence de secret qui se divise selon le type : local déchiffre la valeur stockée, vault la lit en direct depuis Vault, et les deux alimentent ce qui utilise la référence : une connexion à un serveur MCP, le clonage d'un dépôt de compétence, une authentification unique ou le LLM d'un tenant.](./img/secrets-resolution.svg#gh-light-mode-only)
![Organigramme montrant une référence de secret qui se divise selon le type : local déchiffre la valeur stockée, vault la lit en direct depuis Vault, et les deux alimentent ce qui utilise la référence : une connexion à un serveur MCP, le clonage d'un dépôt de compétence, une authentification unique ou le LLM d'un tenant.](./img/secrets-resolution-dark.svg#gh-dark-mode-only)

| | **Local** | **HashiCorp Vault** |
|---|---|---|
| Ce qui est stocké | Les entrées elles-mêmes, chaque valeur étant chiffrée | Uniquement une référence KV v2 : un point de montage et un chemin |
| D'où viennent les valeurs | Du stockage chiffré | De Vault, lues au moment de la résolution |
| Comment les clés sont listées | D'après la table stockée, sans rien déchiffrer | Lues dans Vault à ce moment-là |
| Ce qu'un client peut relire | Les clés uniquement, jamais une valeur, ni en clair ni chiffrée | Les clés uniquement |

## Secrets locaux {#local-secrets}

Les valeurs sont chiffrées en deux couches. Le déploiement a une seule **clé maître**, et chaque tenant a sa propre **clé de données**, créée avec le tenant et stockée chiffrée avec la clé maître. Les valeurs d'un tenant sont chiffrées avec sa propre clé de données : une valeur copiée dans un secret d'un autre tenant ne peut donc pas y être déchiffrée.

| Clé | Ce qu'elle chiffre |
|---|---|
| La clé maître | La clé de données de chaque tenant ; les paramètres propres à la plateforme (le mot de passe SMTP et la clé d'API du LLM de la plateforme) ; la clé de signature de l'autorité qui émet les [certificats d'outils](./approvals.md) ; la clé d'[authentification à deux facteurs](../guides/users-and-groups.md#two-factor-authentication) de chaque utilisateur, puisqu'un compte qui n'appartient à aucun tenant n'a pas de clé de données |
| La clé de données d'un tenant | Les valeurs des secrets locaux de ce tenant ; les identifiants enregistrés sur le tenant (ses identifiants Vault, le secret client de l'authentification unique et sa clé d'API du LLM) ; les clés privées de ses certificats d'outils |

Les clés des entrées restent en clair à côté d'elles, ce qui permet à un sélecteur de les lister sans rien déchiffrer. Aucune valeur n'est jamais renvoyée à un client, sous quelque forme que ce soit : c'est pourquoi la page de détail d'un secret local affiche ses clés avec des valeurs vides.

La clé maître est résolue une fois par processus : elle est prise dans l'environnement si elle y est définie, sinon lue dans un fichier de clé, sinon générée à la première utilisation et écrite dans ce fichier, avec un avertissement dans le journal.

La clé maître peut être [renouvelée par rotation](../operations/configuration.md#rotating-the-master-key) : les anciennes clés continuent de déchiffrer pendant que le backend rechiffre, au démarrage, ce qu'elles protègent. Les clés de données des tenants ne changent pas : rien de ce que possède un tenant n'est rechiffré.

**Sauvegardez cette clé.** Sa perte rend indéchiffrable la clé de données de chaque tenant, et avec elles tous les secrets locaux et identifiants stockés. Et comme cette même clé protège la clé de signature de l'autorité de certification, sa perte empêche aussi d'émettre ou de vérifier des certificats, ce qui bloque tous les appels d'outils MCP. Ces deux éléments figurent dans la [référence de configuration](../operations/configuration.md#secret-management).

## Secrets HashiCorp Vault {#hashicorp-vault-secrets}

Pour un secret reposant sur Vault, A2Flow ne stocke aucune valeur, seulement le point de montage et le chemin où les lire. Les valeurs comme la liste des clés sont récupérées en direct à chaque besoin : la rotation d'une valeur dans Vault prend donc effet sans toucher à A2Flow.

Un secret est toujours lu par le Vault du tenant auquel il appartient. Il s'agit du Vault **propre** au tenant lorsque son administrateur en a connecté un dans les [Paramètres administrateur](../guides/users-and-groups.md#tenant-vault), et sinon du [Vault global](../guides/system-settings.md#global-vault) configuré par un Super administrateur, auquel le tenant se connecte avec [son propre identifiant](../guides/users-and-groups.md#global-vault-credential). L'un comme l'autre s'authentifie avec un jeton statique ou avec des identifiants AppRole ; un jeton AppRole est réutilisé jusqu'à ce que son bail soit presque expiré, puis renouvelé par une nouvelle connexion. Sur le Vault global, chaque tenant possède son propre identifiant : les tenants sont donc séparés par les stratégies Vault attachées à ces identifiants. Sans l'un ni l'autre, les secrets de type `vault` d'un tenant ne peuvent pas être résolus du tout.

## Où a lieu la résolution {#where-resolution-happens}

| Consommateur | Résolu lorsque |
|---|---|
| Les valeurs d'en-tête et d'environnement d'un serveur MCP | La [passerelle](./mcp-gateway-and-proxy.md) les développe pour la connexion que le proxy MCP ouvre vers ce serveur |
| Le mot de passe du dépôt d'une compétence d'agent | Le dépôt est cloné ou récupéré |
| Le secret client de l'authentification unique d'un tenant | Quelqu'un se connecte par [authentification unique](../guides/single-sign-on.md) |
| La clé d'API du LLM d'un tenant, configurée par son administrateur | Un agent du tenant s'exécute |

La résolution étant différée, renommer ou supprimer un secret encore référencé n'échoue pas au moment de la modification. C'est l'utilisation suivante qui échoue, en nommant le secret introuvable ; la raison sous-jacente reste dans le journal du serveur et n'est pas transmise à l'appelant. Une tentative d'authentification unique se termine alors par « L'authentification unique n'est pas disponible pour ce tenant. », et un agent s'arrête sur une erreur au lieu de s'exécuter avec la clé du système.

Seuls les identifiants propres au tenant acceptent un secret. Ceux des [Paramètres système](../guides/system-settings.md) n'appartiennent à aucun tenant et ne peuvent donc pas référencer ses secrets ; la clé du LLM qu'un super administrateur configure pour un tenant n'en provient pas non plus, puisque les serveurs MCP de ce tenant pourraient la référencer.
