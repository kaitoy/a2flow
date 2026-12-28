---
title: Paramètres système
sidebar_position: 13
---

# Paramètres système

Les Paramètres système permettent de configurer le serveur de messagerie par lequel passent les [e-mails de notification](./notifications.md#email-delivery), ainsi que le HashiCorp Vault global. Il existe un seul enregistrement de paramètres pour tout le déploiement, initialisé au premier démarrage avec l'envoi d'e-mails **désactivé** : sur une nouvelle installation, les notifications restent donc dans l'application jusqu'à ce qu'un opérateur active l'envoi. L'adresse à laquelle les utilisateurs ouvrent A2Flow ne se configure pas ici : un opérateur la définit au déploiement — voir [Paramètres du serveur](../operations/configuration.md#server-settings).

Elle conserve aussi le [LLM](#llm) sur lequel s'exécutent les agents de tous les tenants, sauf pour un tenant qui a le sien.

Ouvrez **Paramètres système** dans la barre latérale d'administration. Comme les [Tenants](./users-and-groups.md#tenants), cette section est réservée au **Super administrateur** : les paramètres s'appliquent à toute la plateforme et non à un tenant, si bien qu'aucune exception n'est prévue pour les administrateurs de tenant, et même leur lecture est refusée à quiconque d'autre.

## Les paramètres {#the-settings}

| Champ | Rôle |
|---|---|
| **Envoyer les notifications par e-mail** | L'interrupteur général. Tant qu'il est désactivé, les notifications restent dans l'application et rien n'est envoyé. |
| **Hôte SMTP** / **Port SMTP** | Le relais auquel remettre les messages. |
| **Sécurité** | **STARTTLS** (par défaut), **SSL/TLS** (TLS implicite) ou **Aucun**. |
| **Nom d'utilisateur SMTP** / **Mot de passe SMTP** | Identifiants SMTP AUTH. Laissez le nom d'utilisateur vide pour un relais qui n'en exige pas. |
| **Adresse de l'expéditeur** / **Nom de l'expéditeur** | L'adresse d'envoi et le nom d'affichage facultatif qui l'accompagne. |

L'activation de l'envoi sans hôte ni adresse d'expéditeur est refusée : le formulaire ne peut donc pas être enregistré dans un état qui échouerait silencieusement plus tard.

Chaque champ peut également être défini depuis l'environnement, ce qui permet à un déploiement de livrer sa configuration de messagerie au lieu d'en faire une étape manuelle — voir [E-mail de notification](../operations/configuration.md#notification-email). Ces variables sont réappliquées à chaque démarrage : une valeur définie ainsi écrase donc ce qui a été saisi ici.

Le mot de passe est en **écriture seule**, comme les [secrets](./secrets.md) et les mots de passe des utilisateurs : il n'est jamais réaffiché. Une fois un mot de passe stocké, le champ apparaît vide avec l'indication « Enregistré — laissez vide pour le conserver », et enregistrer en le laissant vide conserve le mot de passe stocké au lieu de l'effacer.

## Le Vault global {#global-vault}

Le Vault global est le HashiCorp Vault (KV v2 uniquement) dans lequel tout tenant **sans Vault propre** lit ses [secrets de type Vault](./secrets.md). L'administrateur d'un tenant peut connecter à la place le Vault propre du tenant dans les [Paramètres administrateur](./users-and-groups.md#tenant-vault), et celui-ci a toujours la priorité.

| Champ | Rôle |
|---|---|
| **Adresse du Vault global** | L'adresse du Vault, commençant par `http://` ou `https://`. Contrairement au Vault propre d'un tenant, il peut se trouver sur un réseau privé. Laissez ce champ vide et enregistrez pour déconnecter le Vault global. |

Seule l'adresse se définit ici. Il n'y a pas d'identifiant partagé : chaque tenant se connecte avec **un identifiant qui lui est propre**, qu'un super administrateur enregistre sur la page du tenant (voir [L'identifiant du Vault global](./users-and-groups.md#global-vault-credential)). Un tenant sans identifiant ne peut pas du tout lire le Vault global.

Les tenants sont cloisonnés **par Vault lui-même** : un secret est lu au **Point de montage Vault** et au **Chemin Vault** qu'il indique, et les stratégies associées à l'identifiant du tenant décident si cette lecture est autorisée. Délivrez à chaque tenant un identifiant dont la stratégie ne couvre que les données de ce tenant — par exemple un AppRole par tenant, avec une stratégie comme celle-ci pour le tenant `acme` :

```hcl
path "secret/data/tenants/acme/*" {
  capabilities = ["read"]
}
```

## Le nombre maximal de Tenants {#tenant-limit}

Le **Nombre maximal de Tenants** limite le nombre de tenants que le déploiement peut contenir. Tous les tenants comptent, y compris les tenants désactivés. Laissez le champ vide pour ne fixer aucune limite, ce qui est l'état d'une installation neuve.

Une fois la limite atteinte, aucun tenant de plus ne peut être créé : un Super administrateur qui en crée un sous [Tenants](./users-and-groups.md#tenants) est refusé avec « Le nombre maximal de Tenants est atteint. », et il en va de même pour un visiteur qui [s'inscrit](../getting-started/sign-up.md). L'écran de connexion cesse aussi de proposer **Créer un compte**. Abaisser la limite sous le nombre actuel ne supprime aucun tenant ; cela empêche seulement d'en créer de nouveaux. Relevez-la ou videz le champ pour refaire de la place.

## Conversions de documents simultanées par tenant {#document-conversions}

Avant qu'une source d'une [base de connaissances](./knowledge-bases.md) soit lue, son document est converti en texte. **Conversions de documents simultanées par tenant** fixe le nombre de documents qu'un tenant peut convertir en même temps sur chaque serveur ; il vaut 2 au départ. Une source au-delà de ce nombre attend son tour en **Lecture**. Elle n'attend que les conversions de son propre tenant : quel que soit le nombre de sources qu'un tenant a en attente, celles des autres tenants continuent d'être converties en parallèle.

Il n'y a pas de limite entre tenants : le nombre de conversions qui tournent en même temps sur un serveur augmente avec le nombre de tenants qui ajoutent des documents. Chaque conversion peut utiliser jusqu'à environ 1 Gio de mémoire. Gardez ce nombre assez bas pour que le serveur ait la mémoire nécessaire aux conversions de tous les tenants susceptibles d'ajouter des documents en même temps.

## La politique de confidentialité {#privacy-policy}

L'**URL de la politique de confidentialité** est l'adresse de la page où l'opérateur du déploiement explique comment les données personnelles des utilisateurs, comme leur nom et leur adresse e-mail, sont utilisées. Une fois qu'elle est définie, l'écran de connexion et celui d'[inscription](../getting-started/sign-up.md) affichent un lien **Politique de confidentialité** au pied du formulaire, qui ouvre la page dans un nouvel onglet. Le lien apparaît à l'adresse principale et à l'adresse propre de chaque tenant.

L'adresse doit commencer par `http://` ou `https://`, et peut se trouver sur un réseau privé. Laissez le champ vide et enregistrez pour retirer le lien, ce qui est l'état d'une installation neuve.

## Le LLM {#llm}

Le LLM est le modèle sur lequel s'exécute chaque agent, et la clé avec laquelle on l'atteint. Ce qui est défini ici est le LLM **du système** : un tenant l'utilise, sauf si un Super administrateur lui en a donné un qui lui est propre ; voir [Le LLM du tenant](./users-and-groups.md#tenant-llm).

| Champ | Rôle |
|---|---|
| **Modèle** | Un nom de modèle Gemini tel que `gemini-helium` ou, pour tout autre fournisseur, `litellm:<fournisseur>/<modèle>`, par exemple `litellm:openai/gpt-6.2-sol`. Choisissez un modèle courant dans la liste de suggestions du champ, ou saisissez tout autre nom. Laissé vide, le modèle par défaut intégré est utilisé. |
| **Clé d'API** | La clé d'API du fournisseur. Elle est **en écriture seule**, comme le mot de passe SMTP : une fois enregistrée, le champ s'affiche vide avec un espace réservé « Enregistré », et enregistrer en le laissant vide conserve la clé stockée. Laissé vide sans clé stockée, la clé définie dans l'environnement du serveur pour ce fournisseur est utilisée. |
| **Qui configure le LLM des nouveaux Tenants** | Le choix de départ de **Qui configure le LLM** pour un tenant à sa création : **Par défaut du système**, **Configuré par un super administrateur** ou **Configuré par l'administrateur du tenant**, comme sur la [page du tenant](./users-and-groups.md#tenant-llm). Il s'applique à tout nouveau tenant, y compris celui créé par l'[inscription](../getting-started/sign-up.md), et ne change aucun tenant existant. |

Un changement atteint une exécution à la prochaine réponse de son agent ; aucun redémarrage n'est nécessaire. Comme les paramètres d'e-mail, les deux champs peuvent aussi être définis depuis l'environnement du serveur, réappliqué à chaque démarrage et qui écrase ce qui a été saisi ici (voir [LLM](../operations/configuration.md#llm)). La configuration d'un fournisseur est décrite dans [Configuration du LLM](../getting-started/llm-configuration.md).

## CAPTCHA d'inscription {#captcha}

Un super administrateur peut demander aux visiteurs de valider un CAPTCHA avant de créer un compte via l'[inscription](../getting-started/sign-up.md). Une nouvelle installation démarre avec **Fournisseur CAPTCHA** réglé sur **Aucun** (désactivé).

| Champ | Rôle |
|---|---|
| **Fournisseur CAPTCHA** | Choisissez **Aucun**, **Cloudflare Turnstile**, **hCaptcha** ou **Google Cloud reCAPTCHA Enterprise**. |
| **Clé de site** | Clé publique affichée dans le widget de la page d'inscription. Requise lorsqu'un fournisseur est sélectionné. |
| **Clé secrète** / **Clé d'API** | Affichée comme **Clé secrète** pour **Cloudflare Turnstile** et **hCaptcha**, et comme **Clé d'API** (une clé d'API Google Cloud autorisée pour reCAPTCHA Enterprise) pour **Google Cloud reCAPTCHA Enterprise**. Elle est en **écriture seule**, comme le mot de passe SMTP : une fois enregistrée, le champ apparaît vide avec l'indication « Enregistré — laissez vide pour le conserver », et enregistrer en le laissant vide conserve la clé stockée. |
| **ID de projet Google Cloud** | Affiché uniquement pour **Google Cloud reCAPTCHA Enterprise**. L'ID du projet Google Cloud propriétaire de la clé de site (requis). |
| **Type de clé** | Affiché uniquement pour **Google Cloud reCAPTCHA Enterprise**. Choisissez **Case à cocher** (les visiteurs valident un défi interactif à case à cocher) ou **Basé sur le score** (les requêtes reçoivent silencieusement un score de 0.0 à 1.0). |
| **Score minimal** | Affiché uniquement pour **Google Cloud reCAPTCHA Enterprise** lorsque **Type de clé** vaut **Basé sur le score**. Score compris entre 0 et 1 requis pour réussir la vérification (0.5 par défaut). |

- Passer directement d'un fournisseur actif à un autre impose de saisir une nouvelle **Clé secrète** ou **Clé d'API**, afin de ne pas réutiliser l'identifiant du fournisseur précédent.
- Enregistrer avec **Fournisseur CAPTCHA** sur **Aucun** efface aussi la **Clé secrète** ou **Clé d'API** enregistrée ; il faut donc la saisir à nouveau pour réactiver le CAPTCHA.
- **Effacer les paramètres CAPTCHA** demande confirmation, remet **Fournisseur CAPTCHA** sur **Aucun**, efface la **Clé de site**, la **Clé secrète** / **Clé d'API** et l'**ID de projet Google Cloud** enregistrés, et réinitialise **Type de clé** sur **Case à cocher** et **Score minimal** sur 0.5.
- Comme les paramètres d'e-mail et de LLM, chaque champ peut aussi être défini depuis l'environnement du serveur, réappliqué à chaque démarrage et qui écrase ce qui a été saisi ici — voir [CAPTCHA](../operations/configuration.md#captcha).

## Vérifier la configuration {#checking-the-configuration}

**Envoyer un e-mail de test** remet un message de test fixe en utilisant les paramètres *enregistrés* : une erreur de configuration apparaît ainsi immédiatement, et non la prochaine fois qu'un workflow déclenche une notification.

1. Enregistrez d'abord les paramètres : le test utilise ce qui est stocké, pas ce qui est à l'écran.
2. Cliquez sur **Envoyer un e-mail de test**.
3. Consultez votre propre boîte de réception. Le destinataire est forcément l'adresse du super administrateur connecté et ne peut pas être changé.

Un échec du relais s'affiche sous forme d'erreur sur la page ; la cause sous-jacente est consignée dans les journaux du serveur.
