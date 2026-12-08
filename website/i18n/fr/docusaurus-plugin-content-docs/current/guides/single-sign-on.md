---
title: Authentification unique
sidebar_position: 3
---

# Authentification unique

Chaque [tenant](../concepts/tenants.md) peut connecter un **fournisseur d'identité (IdP)** compatible OpenID Connect ou SAML 2.0, comme Microsoft Entra ID, Okta, Keycloak ou AD FS. Son personnel se connecte alors avec son compte professionnel, sans mot de passe A2Flow distinct. La première connexion crée le compte A2Flow, et les groupes de l'IdP déterminent à quels [groupes d'utilisateurs](./users-and-groups.md#user-groups) appartient la personne, et donc quels rôles elle détient.

Les mots de passe continuent de fonctionner à côté de l'authentification unique. Les comptes Super administrateur n'appartiennent à aucun tenant et se connectent toujours avec un mot de passe.

## Fonctionnement {#how-it-works}

```mermaid
sequenceDiagram
  participant B as Votre navigateur
  participant A as A2Flow
  participant I as Votre IdP
  B->>A: Vous saisissez le nom du tenant et appuyez sur Se connecter avec SSO
  A-->>B: Vous envoie vers votre IdP
  B->>I: Vous vous connectez avec votre compte professionnel
  I-->>B: Vous renvoie vers A2Flow
  B->>A: Transmet la réponse de l'IdP
  A->>A: Trouve ou crée votre compte, met à jour vos groupes
  A-->>B: Vous êtes connecté
```

## Avant de commencer {#before-you-start}

- Il vous faut le rôle Administrateur dans le tenant.
- Un opérateur doit avoir défini l'URL de base du déploiement au déploiement — voir [Paramètres du serveur](../operations/configuration.md#server-settings). Tant qu'elle n'est pas définie, **Paramètres administrateur** affiche un avertissement à la place des adresses à enregistrer dans votre IdP et l'authentification unique reste indisponible.
- Avec OpenID Connect, A2Flow doit pouvoir joindre votre IdP à une adresse publique. Un IdP sur un réseau privé ne fonctionne qu'une fois son hôte autorisé par l'opérateur ; voir [Authentification unique](../operations/configuration.md#single-sign-on) dans la référence de configuration. Avec SAML, A2Flow ne contacte jamais l'IdP : votre navigateur transporte tout entre les deux.
- Avec SAML, A2Flow doit être ouvert en HTTPS (ou sur `localhost`) : le navigateur ne conserve la connexion en cours au retour de l'IdP que si la liaison est sécurisée.

Pour essayer l'authentification unique sans votre propre IdP, démarrez le Keycloak fourni avec la pile Docker Compose — voir [Essayer l'authentification unique avec Keycloak](../getting-started/docker-compose.md#keycloak).

## La mettre en place {#set-it-up}

Ouvrez **Paramètres administrateur** dans la barre latérale d'administration et trouvez la section **Authentification unique**. Sous **Protocole**, choisissez celui que parle votre IdP (**OpenID Connect** ou **SAML 2.0**), puis suivez les étapes correspondantes ci-dessous. Un tenant utilise un seul protocole à la fois.

Ces champs sont les mêmes pour les deux protocoles :

| Champ | Remarques |
|---|---|
| **Activer l'authentification unique** | L'interrupteur. L'activer exige les paramètres du protocole choisi : avec OpenID Connect, l'URL de l'émetteur, l'ID client et le secret client ; avec SAML, les métadonnées de l'IdP. |
| **Protocole** | **OpenID Connect** ou **SAML 2.0**. Changer de protocole conserve les paramètres de l'autre, inutile donc de les saisir à nouveau, mais enregistrer ce changement dissocie chaque compte de son identité chez l'IdP : voir [À savoir](#things-to-know). |
| **Claim de groupes** / **Attribut de groupes** | Le nom du claim du jeton d'ID (OpenID Connect) ou de l'attribut de l'assertion (SAML) qui liste les groupes d'une personne. `groups`, sauf si votre IdP utilise un autre nom. |
| **Faire confiance aux adresses e-mail de cet IdP** | Désactivé par défaut. Permet à A2Flow de rattacher un compte existant par adresse e-mail même quand l'IdP ne marque pas l'adresse comme vérifiée. Microsoft Entra ID en a besoin, tout comme chaque IdP SAML, puisque SAML n'a aucun moyen de marquer une adresse comme vérifiée. |

### Avec OpenID Connect {#set-up-oidc}

1. Dans votre IdP, enregistrez une nouvelle application pour A2Flow : une application web dotée d'un secret client. Notez son URL de l'émetteur, son ID client et son secret client.
2. Dans A2Flow, appuyez sur **Copier** à côté de **URI de redirection** et enregistrez cette adresse comme URI de redirection de l'application dans votre IdP. Si vos utilisateurs ouvrent A2Flow à l'adresse propre de votre tenant, enregistrez aussi **URI de redirection (adresse du tenant)**.
3. Dans votre IdP, faites en sorte que le jeton d'ID de l'application porte la liste des groupes de chaque personne (le claim de groupes). L'oublier retire les rôles ; voir [À savoir](#things-to-know).
4. Remplissez la section à l'aide du tableau ci-dessous et cochez **Activer l'authentification unique**.
5. Enregistrez. L'enregistrement vérifie que l'URL de l'émetteur est une adresse autorisée (`https`, ou un hôte autorisé par l'opérateur) et, si **Activer l'authentification unique** est cochée, que l'URL de l'émetteur, l'ID client et le secret client sont renseignés. Il ne contacte pas l'IdP, donc le vrai test est la dernière étape.
6. Sur chaque groupe d'utilisateurs qui doit suivre un groupe de l'IdP, ouvrez **Groupes d'utilisateurs**, ouvrez le groupe et renseignez **Groupe IdP** ; voir [Groupes et rôles](#groups-and-roles).
7. Essayez : ouvrez l'écran de connexion, saisissez le nom du tenant et appuyez sur **Se connecter avec SSO**.

| Champ | Remarques |
|---|---|
| **URL de l'émetteur** | L'émetteur OpenID Connect de votre IdP, comme `https://idp.example.com`. |
| **ID client** | L'ID client de l'application dans votre IdP. |
| **Secret client** | Choisissez comment il est fourni. **Saisir la valeur** : en écriture seule, il n'est jamais réaffiché ; une fois enregistré, le champ indique « Enregistré — laissez vide pour le conserver ». **Utiliser un secret** : choisissez une entrée parmi les [secrets](./secrets.md) du tenant, locale ou conservée dans HashiCorp Vault. Elle est lue à chaque connexion : un secret changé là-bas s'applique sans réenregistrer ici. |
| **URI de redirection** | En lecture seule. L'adresse à enregistrer dans votre IdP ; tous les tenants utilisent la même. |
| **URI de redirection (adresse du tenant)** | En lecture seule. L'adresse de retour d'une connexion commencée à l'adresse propre de votre tenant — voir [À l'adresse de votre tenant](#tenant-address). Enregistrez-la aussi si vos utilisateurs ouvrent A2Flow à cette adresse. Absente quand l'adresse du déploiement est une adresse IP. |

### Avec SAML {#set-up-saml}

1. Dans A2Flow, choisissez **SAML 2.0** sous **Protocole**. La section affiche **ID d'entité du SP** et **URL ACS**.
2. Dans votre IdP, enregistrez une nouvelle application SAML pour A2Flow. Appuyez sur **Copier** à côté de chacun et saisissez **ID d'entité du SP** comme ID d'entité de l'application (aussi appelé identifiant ou audience) et **URL ACS** comme URL du service consommateur d'assertions (aussi appelée URL de réponse). Si vos utilisateurs ouvrent A2Flow à l'adresse propre de votre tenant, ajoutez **URL ACS (adresse du tenant)** comme seconde URL ACS.
3. Dans votre IdP, faites en sorte que l'assertion porte, en attributs, l'adresse e-mail de la personne et la liste de ses groupes. Oublier les groupes retire les rôles ; voir [À savoir](#things-to-know). L'IdP doit signer ses réponses, ce que tous les IdP font par défaut.
4. Téléchargez les métadonnées SAML de l'IdP — un document XML que la plupart des IdP proposent sous le nom « métadonnées de fédération » ou « métadonnées de l'IdP » — et collez le document entier dans **Métadonnées de l'IdP (XML)**.
5. Renseignez **Attribut de groupes** avec le nom d'attribut de l'étape 3, cochez **Faire confiance aux adresses e-mail de cet IdP** si les comptes existants doivent être rattachés par adresse e-mail, puis cochez **Activer l'authentification unique**.
6. Enregistrez. L'enregistrement vérifie que les métadonnées indiquent l'IdP, son adresse de connexion et un certificat de signature. Il ne contacte pas l'IdP, donc le vrai test est la dernière étape.
7. Sur chaque groupe d'utilisateurs qui doit suivre un groupe de l'IdP, ouvrez **Groupes d'utilisateurs**, ouvrez le groupe et renseignez **Groupe IdP** ; voir [Groupes et rôles](#groups-and-roles).
8. Essayez : ouvrez l'écran de connexion, saisissez le nom du tenant et appuyez sur **Se connecter avec SSO**.

| Champ | Remarques |
|---|---|
| **Métadonnées de l'IdP (XML)** | Le document de métadonnées de l'IdP, collé tel quel. A2Flow y lit le nom de l'IdP, son adresse de connexion et ses certificats de signature, et n'accepte que les réponses signées avec l'un de ces certificats. |
| **ID d'entité du SP** | En lecture seule. Le nom qu'A2Flow donne à votre tenant, à enregistrer dans votre IdP. Chaque tenant a le sien. |
| **URL ACS** | En lecture seule. L'adresse où l'IdP renvoie les personnes ; tous les tenants utilisent la même. |
| **URL ACS (adresse du tenant)** | En lecture seule. L'adresse de retour d'une connexion commencée à l'adresse propre de votre tenant — voir [À l'adresse de votre tenant](#tenant-address). Enregistrez-la aussi si vos utilisateurs ouvrent A2Flow à cette adresse. Absente quand l'adresse du déploiement est une adresse IP. |

A2Flow cherche l'adresse e-mail et les noms sous les noms d'attribut que les IdP utilisent couramment — `email`, `mail`, `givenName`, `sn` et les noms de claim de Microsoft Entra ID et d'AD FS, entre autres — et prend l'identité de la personne dans le sujet de l'assertion (le name ID). Un name ID transitoire, qui change à chaque connexion, est refusé et la connexion échoue : configurez l'IdP pour qu'il envoie un name ID qui ne change pas, comme un ID persistant ou l'adresse e-mail.

## Se connecter {#signing-in}

Sur l'écran de connexion, saisissez le nom du tenant dans **Tenant** et appuyez sur **Se connecter avec SSO**. Le bouton reste désactivé tant que **Tenant** est vide. Vous êtes envoyé vers votre IdP, vous vous y connectez, puis vous revenez dans A2Flow, connecté. La connexion par nom d'utilisateur et mot de passe fonctionne comme avant.

Se déconnecter d'A2Flow ne vous déconnecte pas de l'IdP : en appuyant de nouveau sur **Se connecter avec SSO**, vous pouvez donc entrer directement.

### À l'adresse de votre tenant {#tenant-address}

Chaque tenant peut aussi être ouvert à sa propre adresse (le nom du tenant devant l'adresse habituelle, p. ex. `acme.a2flow.example.com`), une fois que l'opérateur a mis en place le DNS et un certificat pour elle. L'écran de connexion à cette adresse n'a pas de champ **Tenant** :

| Votre tenant | Ce qui se passe |
|---|---|
| Authentification unique activée | Vous êtes envoyé directement vers votre IdP, sans voir l'écran de connexion. Si vous arrivez par un lien d'un autre site, l'écran affiche plutôt **Se connecter avec SSO**, sur lequel vous cliquez vous-même : ce site ne peut ainsi pas lancer une connexion à votre place. |
| Authentification unique désactivée | L'écran ne demande que **Nom d'utilisateur** et **Mot de passe**. |

Quand vous vous déconnectez, A2Flow affiche une page qui le confirme, avec **Se reconnecter** pour revenir à l'écran de connexion. Avec l'authentification unique activée, ce bouton vous envoie vers votre IdP, qui peut vous reconnecter directement.

Quand une tentative d'authentification unique échoue, vous n'êtes pas renvoyé vers l'IdP. L'écran affiche à la place **Se connecter avec SSO**, et **Se connecter avec un mot de passe** fait apparaître **Nom d'utilisateur** et **Mot de passe** pour un compte qui a un mot de passe. Vous pouvez aussi vous connecter par mot de passe à l'adresse habituelle, en saisissant le nom du tenant dans **Tenant**.

Pour vous connecter par mot de passe sans être envoyé vers l'IdP — pour un compte qui n'a pas d'identité dans l'IdP —, ajoutez `?local` à l'adresse de l'écran de connexion, p. ex. `https://acme.a2flow.example.com/login?local`. L'écran s'ouvre alors avec **Nom d'utilisateur** et **Mot de passe** affichés.

## Messages d'erreur de connexion {#sign-in-errors}

Une tentative échouée vous ramène à l'écran de connexion avec l'un de ces messages.

| Message | Signification et marche à suivre |
|---|---|
| L'authentification unique n'est pas disponible pour ce tenant. | Le nom du tenant est faux, le tenant est désactivé, son authentification unique n'est pas configurée ou pas activée, son secret client provient d'un secret illisible (renommé, supprimé ou dans un Vault injoignable), ou ses métadonnées SAML ne sont plus lisibles. A2Flow ne précise volontairement pas lequel, pour que le message ne serve pas à découvrir quels tenants existent. Vérifiez le nom, puis interrogez l'administrateur de votre tenant. |
| Échec de l'authentification unique. Veuillez réessayer. | L'échange avec l'IdP ne s'est pas terminé (avec SAML, aussi quand la réponse de l'IdP n'est pas signée avec un certificat des métadonnées collées, est adressée à un autre ID d'entité du SP ou à une autre URL ACS, a expiré ou n'a pas été demandée, comme une connexion lancée depuis le portail de l'IdP lui-même), ou l'IdP n'a envoyé aucune adresse e-mail ou une adresse inutilisable, ou deux comptes du tenant partagent votre adresse e-mail, ou un compte portant votre adresse e-mail est déjà rattaché à une autre identité de l'IdP, ou l'adresse e-mail de l'IdP n'est pas de confiance et un compte A2Flow portant cette adresse existe déjà. Dans ce dernier cas, demandez à l'administrateur de votre tenant d'activer **Faire confiance aux adresses e-mail de cet IdP** ou de modifier l'adresse e-mail de l'un des deux comptes. Sinon, réessayez ; si cela échoue encore, demandez à l'administrateur de votre tenant de vérifier les paramètres et l'application enregistrée dans l'IdP. |
| Votre compte est désactivé. | Votre compte A2Flow ou tout votre tenant est désactivé, ou le compte a été supprimé. Un administrateur peut réactiver le compte avec **Activé**. |
| Votre compte auprès du fournisseur d'identité n'est pas autorisé à se connecter à A2Flow. | Vous n'avez pas encore de compte A2Flow et n'appartenez à aucun groupe de l'IdP associé à un groupe d'utilisateurs, ou l'IdP a omis votre liste de groupes parce que vous appartenez à un très grand nombre de groupes. Demandez à l'administrateur de l'IdP de vous ajouter à un groupe associé. |

## Comment une personne est associée à un compte {#account-matching}

À chaque connexion, A2Flow cherche le compte dans cet ordre :

1. **Un compte déjà rattaché à cette identité de l'IdP** est utilisé.
2. **Un compte existant ayant la même adresse e-mail** est rattaché, une seule fois. L'adresse est comparée sans tenir compte de la casse, et n'est acceptée que si l'IdP la marque comme vérifiée ou si **Faire confiance aux adresses e-mail de cet IdP** est activé. Exactement un compte non rattaché doit correspondre ; si deux ou plus correspondent, la connexion échoue.
3. **Sinon, un nouveau compte est créé**, mais seulement pour une personne appartenant à au moins un groupe de l'IdP associé à un groupe d'utilisateurs. Toute autre personne est refusée. Un nouveau compte n'est jamais créé pour une adresse e-mail qu'un compte du tenant possède déjà, ni lorsque l'adresse e-mail de l'IdP est inutilisable ; la connexion échoue alors.

Un nouveau compte reçoit pour nom d'utilisateur le preferred username de l'IdP, sinon la partie de l'adresse e-mail située avant le `@`. Les caractères autres que lettres, chiffres, `.`, `_` et `-` sont supprimés, le nom devient `user` s'il en reste trop peu, et `-2`, `-3`, etc. sont ajoutés quand le nom est déjà pris. Le prénom et le nom viennent de l'IdP. Le compte n'a ni rôle direct ni mot de passe : ses rôles viennent de ses groupes, et un administrateur peut définir un mot de passe plus tard comme solution de secours, que l'utilisateur doit changer à sa prochaine connexion.

Le nom et l'adresse e-mail d'un compte existant ne sont jamais écrasés par ceux de l'IdP.

## Groupes et rôles {#groups-and-roles}

Sur chaque groupe d'utilisateurs, **Groupe IdP** contient la valeur que le claim de groupes de l'IdP (ou, avec SAML, l'attribut de groupes) liste pour ce groupe. Microsoft Entra ID envoie l'ID d'objet du groupe, et non son nom : saisissez donc cet ID. La correspondance est exacte et sensible à la casse.

À chaque connexion SSO, pour chaque groupe d'utilisateurs doté d'un **Groupe IdP** :

- la personne rejoint le groupe quand le claim contient la valeur, et
- le quitte quand il ne la contient pas.

Les groupes d'utilisateurs sans **Groupe IdP** et les rôles accordés directement à un compte ne sont jamais touchés. Les changements de groupes faits dans l'IdP prennent effet à la prochaine connexion SSO de la personne, pas immédiatement.

Les membres d'un groupe doté d'un **Groupe IdP** sont gérés par l'IdP et ne peuvent pas être modifiés à la main. Sur la page du groupe, la liste **Membres** est en lecture seule et indique « Géré par votre IdP », et un tel groupe ne peut pas non plus être ajouté aux **Groupes** d'un utilisateur ni en être retiré. Si vous renseignez **Groupe IdP** sur un groupe qui a déjà des membres, ceux-ci restent jusqu'à la prochaine connexion SSO de chacun.

## À savoir {#things-to-know}

| Situation | Ce qui se passe |
|---|---|
| L'IdP n'envoie pas le claim de groupes, ou le nom de **Claim de groupes** (ou **Attribut de groupes**) ne correspond pas | Toute personne qui se connecte est retirée de tous les groupes associés et perd les rôles que ces groupes lui donnaient. Vérifiez le claim dans l'IdP avant d'activer l'authentification unique. |
| Microsoft Entra ID | Il envoie des ID d'objet de groupe, pas des noms. Pour une personne appartenant à un très grand nombre de groupes, il omet la liste. A2Flow conserve alors les appartenances actuelles de cette personne et ne peut pas lui créer de nouveau compte. Avec SAML, son attribut de groupes s'appelle `http://schemas.microsoft.com/ws/2008/06/identity/claims/groups` ; saisissez-le dans **Attribut de groupes**. |
| Vous modifiez **Protocole**, **URL de l'émetteur** ou **ID client**, ou collez les métadonnées d'un autre IdP | Tous les comptes du tenant sont détachés de leur identité de l'IdP, car l'IdP émet des identités différentes pour une autre application. Coller de nouvelles métadonnées du même IdP (après le renouvellement de son certificat) conserve les rattachements. Les personnes sont rattachées de nouveau par adresse e-mail à leur prochaine connexion, ce qui exige une adresse de confiance (marquée comme vérifiée par l'IdP, ou **Faire confiance aux adresses e-mail de cet IdP** activé). Sinon, la connexion échoue, car l'ancien compte porte encore cette adresse. |
| Quelqu'un est retiré dans l'IdP | Cette personne ne peut plus se connecter par SSO, mais A2Flow ne désactive pas son compte. Décochez **Activé** sur le compte pour bloquer aussi la connexion par mot de passe. |
| Un compte porte le badge **SSO** | Il s'est connecté par authentification unique. Le badge apparaît dans la liste **Utilisateurs** et sur la page de détail du compte. |
| Vos utilisateurs ouvrent A2Flow à l'adresse propre de votre tenant | Une authentification unique commencée là y revient, par **URI de redirection (adresse du tenant)** ou **URL ACS (adresse du tenant)**. Tant que cette adresse n'est pas enregistrée dans votre IdP, votre IdP refuse la connexion. |
| L'IdP SAML renouvelle son certificat de signature | Les connexions échouent jusqu'à ce que vous colliez les nouvelles métadonnées de l'IdP dans **Métadonnées de l'IdP (XML)**. Beaucoup d'IdP publient le nouveau certificat avant la bascule ; coller alors les métadonnées évite toute interruption. |
| Une connexion est lancée depuis le portail de l'IdP lui-même (un lanceur d'applications) | Elle est refusée : A2Flow n'accepte que les réponses à une connexion commencée sur son écran de connexion. Faites pointer la vignette du portail vers l'adresse d'A2Flow. |
| L'IdP SAML chiffre ses assertions | La connexion échoue : A2Flow n'accepte que des assertions signées et non chiffrées. Désactivez le chiffrement des assertions pour l'application A2Flow. |
