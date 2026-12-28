---
title: Utilisateurs, groupes et tenants
sidebar_position: 2
---

# Utilisateurs, groupes et tenants

Trois sections d'administration déterminent qui peut se connecter et à quoi chacun appartient : les comptes individuels, les ensembles nommés qui accordent des rôles en bloc, et le tenant dans lequel tout cela s'inscrit.

![Diagramme de flux montrant un tenant contenant des utilisateurs et des groupes d'utilisateurs, l'appartenance à un groupe rattachant l'utilisateur à ce groupe, et les rôles propres de l'utilisateur comme ceux de ses groupes alimentant ses rôles effectifs.](./img/users-groups-relationship.svg#gh-light-mode-only)
![Diagramme de flux montrant un tenant contenant des utilisateurs et des groupes d'utilisateurs, l'appartenance à un groupe rattachant l'utilisateur à ce groupe, et les rôles propres de l'utilisateur comme ceux de ses groupes alimentant ses rôles effectifs.](./img/users-groups-relationship-dark.svg#gh-dark-mode-only)

Un utilisateur appartient à un tenant au plus et à autant de groupes de ce tenant que nécessaire. Chaque contrôle d'autorisation s'appuie sur l'**union** des rôles accordés au compte et des rôles hérités de ses groupes : voir [Rôles et autorisations](../concepts/authorization.md).

## Utilisateurs {#users}

Ouvrez **Utilisateurs** dans la barre latérale d'administration pour gérer les comptes. La liste affiche une ligne par compte ; cliquez sur un nom d'utilisateur pour ouvrir sa page de détail, où vous pouvez modifier les mêmes champs ou supprimer le compte.

| Champ | Remarques |
|---|---|
| **Nom d'utilisateur** | Unique au sein du tenant. Non modifiable après la création. |
| **Prénom** / **Nom** | Affichés ensemble comme nom d'affichage partout où un utilisateur est nommé. |
| **E-mail** | Adresse à laquelle sont envoyés les e-mails de notification. |
| **Mot de passe** | Jamais réaffiché. En modification, le laisser vide conserve le mot de passe actuel. En définir un nouveau déconnecte l'utilisateur partout où il est connecté. Un mot de passe que vous définissez pour quelqu'un d'autre, à la création ou en modification, doit être changé par cet utilisateur à sa prochaine connexion — voir [Un mot de passe défini par un administrateur](#password-set-by-an-admin). |
| **Compte de service** | Défini à la création uniquement. Un compte qui ne peut pas se connecter et n'agit que par des [Personal Access Tokens (PAT)](./personal-access-tokens.md#service-accounts) : il n'a donc ni **Mot de passe** ni authentification à deux facteurs. |
| **Activé** | Décochez-le pour bloquer la connexion sans supprimer le compte. Dans la liste, un compte désactivé apparaît estompé et porte un petit badge sur son avatar : la colonne **Activé** elle-même peut donc être masquée depuis le sélecteur de colonnes. |
| **E-mail vérifié** | Les adresses non vérifiées sont ignorées par l'[envoi des e-mails](./notifications.md#email-delivery). Voir [Vérification de l'adresse e-mail](#email-verification). |
| **Rôles** | Une case à cocher par rôle : voir ci-dessous. |
| **Groupes** | Appartenances aux groupes, modifiables depuis l'un ou l'autre côté. |

Un compte qui s'est connecté par [authentification unique](./single-sign-on.md) porte le badge **SSO** dans la liste et sur sa page de détail. Les comptes créés ainsi n'ont pas de mot de passe tant qu'un administrateur n'en définit pas un, que l'utilisateur doit alors changer à sa prochaine connexion.

### Rôles {#roles}

Le formulaire de création et la page de détail comportent un sélecteur de rôles, avec une case à cocher par rôle, et la liste affiche une colonne **Rôles**.

- **Super administrateur** n'est proposé qu'à un Super administrateur connecté. Toute autre tentative de l'accorder ou de le retirer est refusée.
- Super administrateur exclut tous les autres rôles : le cocher désactive les autres (et inversement), avec une indication qui en explique la raison.
- La colonne Rôles ne peut être ni triée ni filtrée, car les rôles sont stockés sous forme de liste et non de valeur unique.

**Rôles issus des groupes.** Le sélecteur ne modifie que les attributions **directes**. Les rôles hérités d'un [groupe d'utilisateurs](./users-and-groups.md#user-groups) apparaissent en dessous, sous **Rôles issus des groupes**, sous forme de puces en lecture seule : seule une modification du groupe peut les changer. La colonne Rôles de la liste affiche les deux, les rôles hérités étant estompés, de sorte que l'on voit d'emblée quelles attributions cette page permet de modifier.

### Groupes {#groups}

Les appartenances actuelles s'affichent sous forme de puces amovibles ; **Sélectionner des groupes…** ouvre un tableau paginé et filtrable des groupes du tenant pour en ajouter d'autres. Le bouton est masqué pour un compte à portée plateforme (un Super administrateur ou l'utilisateur système créé à l'initialisation), qui n'appartient à aucun tenant et ne peut donc jamais être membre. La même appartenance se modifie aussi du côté du [groupe](./users-and-groups.md#user-groups).

### Agir en tant que {#impersonate}

Les lignes des utilisateurs à la place desquels vous avez le droit d'agir portent une action **Agir en tant que**. Elle est masquée sur votre propre ligne, sur celle de tout Super administrateur et, sauf si vous êtes Super administrateur, sur celle de tout Administrateur. Une fois votre choix confirmé, vous arrivez sur la page de bienvenue en agissant en tant que cet utilisateur. Voir [Emprunt d'identité](../concepts/impersonation.md) pour l'ensemble des règles et la manière d'arrêter.

### Vérification de l'adresse e-mail {#email-verification}

Lorsque vous enregistrez un utilisateur ou modifiez son **E-mail**, A2Flow envoie un lien à cette adresse. L'adresse est vérifiée dès que l'utilisateur ouvre le lien et appuie sur **Vérifier l'adresse e-mail** ; il n'a pas besoin d'être connecté.

| Situation | Ce qui se passe |
|---|---|
| Le lien a plus de 24 heures, ou l'adresse a changé depuis | Le lien est refusé. Appuyez sur **Envoyer l'e-mail de vérification** sur la page de détail de l'utilisateur pour en envoyer un nouveau. |
| Vous modifiez une adresse vérifiée | **E-mail vérifié** est décoché et la nouvelle adresse reçoit un lien. |
| Vous cochez **E-mail vérifié** vous-même | Vous vous portez garant de l'adresse et aucun lien n'est envoyé. |
| Le compte est un compte de service ou un Super administrateur | Aucun lien n'est envoyé. Cochez **E-mail vérifié** vous-même. |
| L'envoi d'e-mails est désactivé, ou le déploiement n'a pas d'[URL de base](../operations/configuration.md#server-settings) | Aucun lien n'est envoyé. Cochez **E-mail vérifié** vous-même. |

Un utilisateur non vérifié peut tout de même se connecter ; seuls les [e-mails de notification](./notifications.md#email-delivery) ne lui sont pas envoyés. **Journaux d'audit** → **E-mails** liste chaque message et indique s'il a été envoyé.

### Supprimer un utilisateur {#deleting-a-user}

La suppression d'un compte auquel rien d'autre ne fait référence l'efface purement et simplement. Un compte qui possède encore des enregistrements (tout ce qu'il a créé ou mis à jour en dernier) est conservé, désactivé et masqué de la liste des utilisateurs, afin que ces enregistrements continuent d'afficher un nom. Dans les deux cas, le compte ne peut plus se connecter.

Les enregistrements n'affichent jamais un identifiant d'utilisateur brut. Chaque page de détail et chaque liste résout le propriétaire en nom ; deux comptes reçoivent à la place un libellé, car ils possèdent des enregistrements au-delà des frontières des tenants : le compte interne s'affiche **Utilisateur système**, et un Super administrateur que vous ne pouvez pas voir s'affiche **Super administrateur**.

## Échecs de connexion {#failed-sign-ins}

Des mots de passe erronés à répétition verrouillent un compte pendant un certain temps. Une fois atteint le nombre d'échecs fixé par **Échecs de connexion avant verrouillage** pour le même nom d'utilisateur (et le même tenant) sur la durée fixée par **Minutes de verrouillage** (5 échecs en 15 minutes, sauf si le tenant a changé ces valeurs), l'écran de connexion refuse même le mot de passe correct et indique combien de minutes patienter. Le verrou se lève dès que le plus ancien de ces échecs atteint l'ancienneté fixée par **Minutes de verrouillage**. Les tentatives envoyées au même moment comptent de la même façon : seuls les mots de passe qui tiennent dans la limite sont vérifiés, et les autres tentatives sont refusées comme si le compte était déjà verrouillé.

Chaque tenant définit ses propres valeurs. Pour les changer dans votre tenant, ouvrez **Paramètres administrateur** dans la barre latérale d'administration (le rôle Administrateur est requis) :

| Champ | Remarques |
|---|---|
| **Échecs de connexion avant verrouillage** | Nombre d'échecs qui verrouille un compte. De 1 à 100 ; 5 par défaut. |
| **Minutes de verrouillage** | Nombre de minutes sur lequel les échecs sont comptés, et durée pendant laquelle un compte verrouillé le reste. De 1 à 1440 (un jour) ; 15 par défaut. |

Un Super administrateur modifie ces deux mêmes champs sur la page de détail d'un tenant, sous **Tenants**, ou ouvre **Paramètres administrateur** après avoir choisi ce tenant comme tenant actif. Les comptes qui n'appartiennent à aucun tenant, comme `root`, utilisent toujours les valeurs par défaut.

Une connexion réussie remet à zéro le compteur d'échecs du compte. Un nom d'utilisateur inexistant est verrouillé après le même nombre d'échecs : un verrouillage ne révèle donc jamais si un compte existe. Personne n'a besoin de déverrouiller un compte : le verrou se lève de lui-même.

Avec l'[authentification à deux facteurs](#two-factor-authentication), un code erroné compte aussi comme un échec, et un mot de passe correct ne remet rien à zéro tant que le code n'est pas accepté lui aussi.

## Authentification à deux facteurs {#two-factor-authentication}

Avec l'authentification à deux facteurs activée, la connexion demande, en plus de votre mot de passe, un code affiché par une application d'authentification sur votre téléphone. Toute application qui lit un code QR TOTP standard convient, par exemple :

- Google Authenticator
- Microsoft Authenticator
- FreeOTP

Elle ne s'applique qu'à la connexion par mot de passe. Une connexion par [authentification unique](./single-sign-on.md) ne demande jamais de code : demander ou non un second facteur relève du fournisseur d'identité.

| Qui | Où | Quoi |
|---|---|---|
| Vous | La carte **Authentification à deux facteurs** de **Profil** | L'activer ou la désactiver pour vous |
| Un administrateur | La case **Authentification à deux facteurs** de la page de détail d'un utilisateur, sous **Utilisateurs** | L'activer ou la désactiver pour un utilisateur du tenant |
| Un administrateur | **Exiger l'authentification à deux facteurs** dans **Paramètres administrateur** | L'exiger de tous les membres du tenant |

### L'activer {#turning-it-on}

1. Ouvrez **Profil** depuis le bouton de profil de la barre d'application.
2. Dans la carte **Authentification à deux facteurs**, saisissez votre **Mot de passe actuel** et cliquez sur **Activer**.

L'application n'est pas encore enregistrée : vous le faites à votre prochaine connexion. D'ici là, la carte indique que vous enregistrerez une application d'authentification à votre prochaine connexion.

### Se connecter avec un code {#signing-in-with-a-code}

```mermaid
flowchart LR
  A[Nom d'utilisateur et mot de passe] --> B{Application enregistrée ?}
  B -- Non --> C[Scanner le code QR<br/>et saisir le code]
  B -- Oui --> D[Saisir le code]
  C --> E[Connecté]
  D --> E
```

La première fois, la page de connexion affiche un code QR une fois le mot de passe accepté :

1. Dans votre application d'authentification, ajoutez un compte et scannez le code QR. Si l'appareil photo ne parvient pas à le lire, saisissez plutôt la clé affichée en dessous.
2. Saisissez le code à 6 chiffres affiché par l'application dans **Code d'authentification** et cliquez sur **Vérifier**.

Ensuite, la page ne demande plus que le code. Chaque code n'est accepté qu'une fois, et seulement pendant environ une minute et demie autour du moment où l'application l'affiche ; si un code est refusé, saisissez le suivant. Saisissez le code dans les 5 minutes qui suivent le mot de passe, sinon reconnectez-vous depuis le début. **Retour** revient aux champs du mot de passe.

### Mémoriser un appareil {#remembering-a-device}

Pour ne plus saisir de code sur un appareil que vous utilisez souvent, cochez **Mémoriser cet appareil pendant 30 jours** avant de cliquer sur **Vérifier**. Pendant les 30 jours suivants, ce navigateur ne demande que votre mot de passe, même après une déconnexion. Passé ce délai, saisissez un code et cochez de nouveau la case.

Ne la cochez pas sur un ordinateur partagé. Un navigateur ne mémorise qu'un utilisateur à la fois : si quelqu'un d'autre coche la case dans le même navigateur, un code vous est de nouveau demandé.

Dans les cas suivants, tous les appareils que vous avez fait mémoriser demandent de nouveau un code :

- Votre mot de passe est changé, par vous ou par un administrateur.
- L'authentification à deux facteurs est désactivée, ou vous enregistrez une nouvelle application.

Effacer les cookies d'un navigateur a le même effet pour ce navigateur. Si vous perdez un appareil mémorisé, changez votre mot de passe.

### La désactiver, et un téléphone perdu {#turning-it-off}

Pour la désactiver vous-même, saisissez votre **Mot de passe actuel** dans la carte **Authentification à deux facteurs** et cliquez sur **Désactiver**. L'application enregistrée est supprimée en même temps.

Si vous perdez votre téléphone, demandez à un administrateur. Sur votre page de détail sous **Utilisateurs**, l'administrateur décoche **Authentification à deux facteurs** et clique sur **Enregistrer**, ce qui supprime l'application enregistrée. Si vous devez continuer à utiliser l'authentification à deux facteurs, il la coche de nouveau et enregistre : vous enregistrez une nouvelle application à votre prochaine connexion. Un badge **2FA** à côté de l'avatar indique qu'un utilisateur a enregistré une application.

### L'exiger dans le tenant {#requiring-it}

Un administrateur ouvre **Paramètres administrateur** et coche **Exiger l'authentification à deux facteurs**. Un Super administrateur trouve la même case sur la page de détail d'un tenant, sous **Tenants**. À partir de là :

- Toute personne du tenant qui se connecte avec un mot de passe a besoin d'un code. Celles qui n'ont pas d'application enregistrée en enregistrent une à leur prochaine connexion.
- La carte **Authentification à deux facteurs** de **Profil** indique que le tenant l'exige et ne propose aucun moyen de la désactiver.
- Les personnes déjà connectées le restent ; l'exigence s'applique à partir de leur prochaine connexion.

Les comptes qui n'appartiennent à aucun tenant, comme `root`, ne sont concernés par le paramètre d'aucun tenant, mais peuvent l'activer pour eux-mêmes.

## Le Vault du tenant {#tenant-vault}

Les [secrets de type Vault](./secrets.md) d'un tenant sont lus depuis un HashiCorp Vault (KV v2 uniquement). Un tenant peut connecter **son propre** Vault ; sinon, il lit depuis le **Vault global** qu'un Super administrateur configure dans [Paramètres système](./system-settings.md#global-vault), en s'y connectant avec l'[identifiant du Vault global](#global-vault-credential) propre au tenant.

```mermaid
flowchart LR
  S["Secret de type Vault"] --> Q{"Le tenant a-t-il son propre Vault ?"}
  Q -- oui --> T["Le Vault du tenant<br/>Point de montage Vault / Chemin Vault définis sur le secret"]
  Q -- non --> G["Le Vault global<br/>Point de montage Vault / Chemin Vault définis sur le secret,<br/>lus avec l'identifiant propre au tenant"]
```

Pour connecter le Vault propre au tenant, ouvrez **Paramètres administrateur** dans la barre latérale d'administration (le rôle Administrateur est requis). Un Super administrateur ouvre la même page après avoir choisi ce tenant comme tenant actif.

| Champ | Remarques |
|---|---|
| **Adresse Vault** | L'adresse du Vault, commençant par `http://` ou `https://`. Elle doit être joignable sur une adresse publique : une adresse de réseau privé ou de la machine locale est rejetée. Laissez-la vide et enregistrez pour déconnecter le Vault du tenant, ce qui supprime aussi l'identifiant stocké ; le tenant revient alors au Vault global. |
| **Méthode d'authentification Vault** | **Jeton** pour un jeton statique, ou **AppRole** pour un ID de rôle et un ID de secret qu'A2Flow échange contre un jeton de courte durée. |
| **ID de rôle Vault** / **Point de montage AppRole** | AppRole uniquement. Le point de montage est `approle` par défaut. |
| **Jeton Vault** / **ID de secret Vault** | L'identifiant correspondant à la méthode choisie. Il n'est jamais réaffiché : une fois enregistré, le champ indique « Enregistré — laissez vide pour le conserver ». Changer de méthode d'authentification ou d'**Adresse Vault** oblige à en saisir un nouveau. |

Enregistrer une adresse sans identifiant, ou AppRole sans ID de rôle, est rejeté avec une erreur. Un tenant qui n'a ni Vault propre ni identifiant pour le Vault global ne peut pas résoudre ses secrets de type Vault.

## Le LLM du tenant {#tenant-llm}

Les agents s'exécutent sur le LLM défini dans [Paramètres système](./system-settings.md#llm). Un Super administrateur peut donner à un tenant le sien — un autre modèle, ou la clé d'API propre du tenant, par exemple pour facturer son usage séparément — et décide qui le saisit.

Ouvrez le tenant sous **Tenants**, puis choisissez **Qui configure le LLM** :

| Option | Effet |
|---|---|
| **Par défaut du système** | Le tenant utilise le LLM du système. Un nouveau tenant commence ainsi, sauf si un Super administrateur a [choisi une autre valeur par défaut](./system-settings.md#llm) dans Paramètres système. |
| **Configuré par un super administrateur** | Les champs **Modèle** et **Clé d'API** apparaissent sur la page du tenant, et le Super administrateur les remplit. |
| **Configuré par l'administrateur du tenant** | Les Administrateurs du tenant les saisissent dans **Paramètres administrateur**, dans une section **LLM** qui n'apparaît que pour un tenant réglé sur cette option. Tant qu'ils ne l'ont pas fait, les agents du tenant ne s'exécutent pas. |

Les deux champs fonctionnent comme dans [Paramètres système](./system-settings.md#llm), et la clé d'API est **en écriture seule**. Ce que signifie un champ vide dépend de qui les remplit :

| Qui configure le LLM | Un champ vide |
|---|---|
| **Configuré par un super administrateur** | Utilise la valeur du système ; un tenant peut donc ne changer que le modèle et garder la clé du système, ou l'inverse. |
| **Configuré par l'administrateur du tenant** | Rien ne bascule sur le LLM du système : le modèle et une clé d'API propre au tenant sont tous deux obligatoires, et enregistrer l'un sans l'autre est refusé avec une erreur. Tant que les deux ne sont pas renseignés, les agents du tenant s'arrêtent sur une erreur, si bien que son usage n'est jamais facturé à la clé du système. |

Dans **Paramètres administrateur**, les administrateurs du tenant choisissent comment la **Clé d'API** est fournie : **Saisir la valeur**, ou **Utiliser un secret** pour choisir une entrée parmi les [secrets](./secrets.md) du tenant, par exemple une entrée conservée dans HashiCorp Vault. Le secret est lu à chaque exécution d'un agent : une clé changée là-bas s'applique sans réenregistrer. S'il est illisible, l'agent s'arrête sur une erreur au lieu de basculer sur la clé du système. Un super administrateur saisit toujours la clé directement : une clé payée par le système ne va jamais dans les secrets d'un tenant, que les serveurs MCP de ce tenant pourraient utiliser.

Ce qui a été saisi est conservé quand vous changez d'option, mais ne s'applique que tant que l'une des deux dernières est choisie. Choisir **Configuré par l'administrateur du tenant** fait exception : le modèle, la clé d'API et le secret choisi sont effacés, si bien que les administrateurs du tenant partent de champs vides plutôt que de ce qu'un super administrateur a saisi.

## Votre propre compte {#your-own-account}

Cliquez sur le bouton de profil dans la barre d'application et choisissez **Profil** pour consulter votre compte. La page s'ouvre sur une carte d'identité : une bannière, votre avatar à cheval sur son bord inférieur, votre nom d'affichage en titre et, à côté, votre `@username`, vos rôles et des pastilles d'état. Viennent ensuite deux cartes en lecture seule, une carte **Préférences**, une carte **Mot de passe**, une carte **Authentification à deux facteurs** et une carte **Personal Access Tokens (PAT)** :

| Carte | Contenu |
|---|---|
| **Compte** | Nom d'utilisateur, e-mail, prénom et nom |
| **Accès** | Rôles, Rôles issus des groupes et Groupes |
| **Préférences** | La [langue](#language) d'affichage des écrans |
| **Mot de passe** | Le formulaire pour [changer votre mot de passe](#password) |
| **Authentification à deux facteurs** | Si vous vous connectez aussi avec un code, et le bouton pour [l'activer ou la désactiver](#two-factor-authentication) |
| **Personal Access Tokens (PAT)** | Vos [jetons](./personal-access-tokens.md) pour les programmes qui appellent l'API, avec **Émettre un jeton** tant que votre tenant [laisse les membres émettre les leurs](./personal-access-tokens.md#letting-members-issue-their-own) |

**Compte** et **Accès** sont en lecture seule : modifier ces attributs requiert le rôle Administrateur et la page de détail de l'utilisateur côté administration. Vous pouvez vous-même modifier votre langue, votre mot de passe, l'authentification à deux facteurs, vos Personal Access Tokens et votre avatar, sur lequel il suffit de cliquer.

### Langue {#language}

Les écrans d'A2Flow existent en English, 日本語, Español, 简体中文, 한국어 et Français. Chaque langue est listée sous son propre nom : vous trouvez donc la vôtre quelle que soit la langue affichée à l'écran.

1. Ouvrez **Profil** depuis le bouton de profil de la barre d'application.
2. Dans la carte **Préférences**, choisissez une **Langue**. L'écran change aussitôt et reste dans cette langue sur tous les navigateurs où vous vous connectez.

Choisir **Utiliser la langue du navigateur**, l'option par défaut, laisse le choix aux réglages de langue de votre navigateur. Un navigateur réglé sur une autre langue que celles-ci obtient l'anglais.

| Situation | Langue affichée |
|---|---|
| Connecté, avec une langue choisie | Cette langue |
| Connecté, en suivant le navigateur | Celle du navigateur, sinon l'anglais |
| La page de connexion | La dernière langue utilisée dans ce navigateur, sinon celle du navigateur |
| En agissant en tant qu'un autre utilisateur ([emprunt d'identité](../concepts/impersonation.md)) | La vôtre, pour que vous puissiez lire l'écran. Le contrôle **Langue** est désactivé |

La langue couvre ce qu'A2Flow dit lui-même : le texte des écrans, les messages et les erreurs de validation, ainsi que la formulation de ses propres notifications. Ces éléments restent tels qu'ils ont été écrits :

- Tout ce que des personnes ou des agents ont écrit : noms, descriptions, titres d'approbation, réponses de discussion. L'agent répond dans la langue de la conversation, et non dans celle définie ici.
- La raison technique jointe à certaines erreurs, affichée en anglais après le message traduit.
- Les [e-mails de notification](./notifications.md#email-delivery), qui sont en anglais.

### Mot de passe {#password}

1. Ouvrez **Profil** depuis le bouton de profil de la barre d'application.
2. Dans la carte **Mot de passe**, saisissez votre **Mot de passe actuel**, puis un **Nouveau mot de passe** de 12 à 72 caractères, et le même à nouveau dans **Confirmez le nouveau mot de passe**.
3. Cliquez sur **Changer le mot de passe**.

Le navigateur depuis lequel vous l'avez changé reste connecté ; tous les autres navigateurs connectés à votre compte sont déconnectés. Le changement est refusé avec une erreur si le mot de passe actuel est incorrect, ce qui compte aussi comme une [connexion échouée](#failed-sign-ins), ou si le nouveau est identique à l'actuel.

La carte n'est pas affichée pour un compte qui se connecte uniquement par [authentification unique](./single-sign-on.md), car il n'a pas de mot de passe. Elle est désactivée lorsque vous agissez en tant qu'un autre utilisateur.

#### Un mot de passe défini par un administrateur {#password-set-by-an-admin}

Lorsqu'un administrateur crée votre compte ou vous définit un nouveau mot de passe, vous devez le remplacer par un mot de passe connu de vous seul avant de pouvoir faire quoi que ce soit d'autre :

```mermaid
flowchart LR
  A[Un administrateur crée votre compte<br/>ou définit un nouveau mot de passe] --> B[Vous vous connectez]
  B --> C[Écran Changez votre mot de passe]
  C -- Changer le mot de passe --> D[La page où vous alliez]
  C -- Se déconnecter --> E[Déconnecté]
```

L'écran **Changez votre mot de passe** comporte les trois mêmes champs que la carte **Mot de passe**. Aucun autre écran ne s'ouvre tant que le mot de passe n'est pas changé.

Ces comptes ne sont jamais concernés :

- `root` et l'`admin` initial, créés au premier démarrage d'A2Flow — voir [Utilisateurs initiaux](../operations/configuration.md#seeded-users)
- Les comptes créés par [inscription](../getting-started/sign-up.md)
- Un administrateur qui définit son propre mot de passe sur la page de détail **Utilisateurs**

### Avatars {#avatars}

Chaque utilisateur a un avatar, affiché sur le bouton de profil ainsi que dans la liste et la page de détail des utilisateurs côté administration. Par défaut, il est généré à partir du tenant et du nom d'utilisateur : aucune image n'est stockée, et un même nom d'utilisateur dans deux tenants obtient deux visages distincts.

Cliquer sur l'avatar de votre page Profil ouvre une boîte de dialogue offrant deux façons de le changer :

- **Importer** une image personnalisée : PNG, JPEG, WebP ou GIF, jusqu'à 2 Mo. L'import est validé immédiatement et ferme la boîte de dialogue. Supprimer l'image rétablit l'avatar généré.
- **Personnaliser** l'avatar généré en modifiant la palette de couleurs dont il est tiré. La palette est le seul état non enregistré de la boîte de dialogue : **Rétablir les valeurs par défaut** ramène les nuances d'origine, **Enregistrer** les valide, et fermer la boîte de dialogue abandonne tout ce qui n'est pas enregistré.

| Priorité | Utilisé lorsque |
|---|---|
| 1. Image importée | Une image a été importée |
| 2. Avatar généré, palette personnalisée | Une palette a été enregistrée |
| 3. Avatar généré, palette par défaut | Aucun des deux |

La graine décide toujours quelle couleur va où : les utilisateurs restent donc visuellement distincts, même avec une palette commune. Une palette identique à celle par défaut est stockée comme une absence de palette : réinitialiser puis enregistrer l'efface donc réellement. La modification de l'avatar relève uniquement de l'utilisateur lui-même : la page de détail de l'utilisateur côté administration l'affiche en lecture seule.

## Groupes d'utilisateurs {#user-groups}

Ouvrez **Groupes d'utilisateurs** dans la barre latérale d'administration pour gérer les groupes, ces ensembles nommés d'utilisateurs qui accordent leurs rôles à chaque membre. Un groupe appartient à un seul tenant, et son nom y est unique.

| Champ | Remarques |
|---|---|
| **Nom** | Unique au sein du tenant. |
| **Description** | Texte libre. |
| **Rôles accordés** | Détenus par chaque membre, en plus de ses propres attributions. |
| **Membres** | Les comptes du groupe. |
| **Groupe IdP** | Facultatif. Associe le groupe à un groupe du fournisseur d'identité du tenant ; voir [Authentification unique](./single-sign-on.md#groups-and-roles). Les membres d'un tel groupe sont gérés par l'IdP et ne peuvent pas être modifiés à la main : **Membres** est en lecture seule et indique « Géré par votre IdP ». |
| **Étiquettes** | Libellés servant à classer les groupes, partagés avec les autres sections dotées d'étiquettes. Ici, une étiquette de contrôle d'accès donne à chaque membre l'accès aux enregistrements qui la portent. |

**Rôles accordés** utilise le même sélecteur que les pages Utilisateurs, sans **Super administrateur** : un groupe ne peut jamais l'accorder, et l'option est masquée pour tout le monde, Super administrateurs compris. Comme un Super administrateur n'appartient à aucun tenant, il ne peut pas non plus être membre.

Les **Étiquettes** relèvent du même vocabulaire, commun à tout le tenant, que celui des secrets et des autres registres dotés d'étiquettes. Le formulaire de création et la page de détail comportent un sélecteur **Étiquettes**, et la liste une colonne **Étiquettes** filtrable : voir [Étiquettes](./tags.md). Un groupe est aussi l'endroit où l'accès s'accorde : attacher une [étiquette de contrôle d'accès](./tags.md#access-control-tags) à un groupe permet à ses membres de voir les enregistrements qui la portent, et un administrateur peut attacher une telle étiquette à un groupe sans la détenir lui-même.

Les **Membres** s'affichent sous forme de puces amovibles ; **Sélectionner des membres…** ouvre un tableau paginé et filtrable des utilisateurs du tenant. Les comptes à portée plateforme n'y figurent pas, car ils n'appartiennent à aucun tenant. Renseigner les membres remplace intégralement les appartenances ; ne pas toucher au champ lors d'une modification les laisse telles quelles. La même appartenance se modifie aussi du côté de chaque [utilisateur](./users-and-groups.md#users).

Rien n'est copié sur la fiche de l'utilisateur : changer les rôles ou les membres d'un groupe prend donc effet pour toutes les personnes concernées dès leur prochaine requête. **Supprimer** un groupe ne touche pas aux comptes, mais retire les rôles qu'il leur accordait.

L'écriture dans cette section requiert le rôle Administrateur. La lecture reste ouverte : un utilisateur sans ce rôle voit quand même la liste et une page de détail en lecture seule.

## Tenants {#tenants}

Ouvrez **Tenants** dans la barre latérale d'administration pour gérer les tenants, la frontière organisationnelle de plus haut niveau du fonctionnement multi-tenant. Ce que cette frontière implique pour tout le reste, et la façon dont un Super administrateur choisit le tenant à utiliser, sont traités dans [Tenants](../concepts/tenants.md) ; cette section porte sur les enregistrements eux-mêmes.

Contrairement à toutes les autres sections d'administration, celle-ci est **réservée au Super administrateur** (l'administrateur d'un tenant change le verrouillage de connexion, le Vault propre de celui-ci, son [authentification unique](./single-sign-on.md) et, si un Super administrateur la lui confie, son LLM dans **Paramètres administrateur**). Elle est masquée de la barre latérale et de la page de bienvenue pour tous les autres rôles, et les écritures venant de quiconque d'autre sont refusées.

| Champ | Remarques |
|---|---|
| **Nom d'affichage** | Le libellé lisible. Unique. |
| **Nom** | Un identifiant compatible avec les URL, en minuscules et en kebab-case. Unique et non modifiable après la création. |
| **Activé** | Décochez-le pour désactiver un tenant sans le supprimer : ses utilisateurs ne peuvent plus se connecter, et toute personne déjà connectée est déconnectée à sa prochaine requête. |
| **Échecs de connexion avant verrouillage** / **Minutes de verrouillage** | La façon dont les échecs de connexion verrouillent les comptes du tenant : voir [Échecs de connexion](#failed-sign-ins). |
| **Qui configure le LLM** | Si le tenant utilise le LLM du système ou un LLM saisi par un Super administrateur ou par l'administrateur du tenant : voir [Le LLM du tenant](#tenant-llm). |
| **Connexion au Vault global** | Cochez-la pour enregistrer l'identifiant du tenant pour le Vault global : voir ci-dessous. |

### L'identifiant du Vault global {#global-vault-credential}

Un tenant sans Vault propre lit le [Vault global](./system-settings.md#global-vault) avec un identifiant qui n'appartient qu'à lui. Seul un Super administrateur l'enregistre, sur la page de détail du tenant ; l'administrateur du tenant ne le voit jamais.

| Champ | Remarques |
|---|---|
| **Connexion au Vault global** | Affiche les champs ci-dessous. Décochez-la et enregistrez pour supprimer l'identifiant stocké. |
| **Méthode d'authentification Vault** | **Jeton** ou **AppRole**, comme pour le [Vault propre d'un tenant](#tenant-vault). |
| **ID de rôle Vault** / **Point de montage AppRole** | AppRole uniquement. Le point de montage est `approle` par défaut. |
| **Jeton Vault** / **ID de secret Vault** | En écriture seule, comme tout autre identifiant Vault. Changer de méthode d'authentification oblige à en saisir un nouveau. |

Émettez l'identifiant dans Vault avec une stratégie qui n'autorise la lecture que des données de ce tenant. C'est cette stratégie qui sépare les tenants sur le Vault global : un secret peut indiquer n'importe quel **Point de montage Vault** et **Chemin Vault**, et Vault refuse la lecture si l'identifiant du tenant ne les couvre pas.

Un tenant **Default** est créé au premier démarrage et contient l'utilisateur `admin` initial. Un tenant ne peut pas être supprimé tant qu'un utilisateur lui est encore affecté : réaffectez ou supprimez d'abord ces comptes.
