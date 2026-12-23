---
title: Données collectées
sidebar_position: 5
---

# Données collectées

Un workflow peut collecter des données sous une forme fixe et les conserver dans des enregistrements consultables d'une exécution à l'autre : par exemple, toutes les instances EC2 demandées, avec la personne qui les a approuvées et le résultat.

1. Un Développeur ou un Administrateur enregistre un **schéma de données**, c'est-à-dire les champs d'un enregistrement.
2. Dans la conception d'un workflow, le schéma est attribué aux tâches qui collectent ces données.
3. Quand le workflow s'exécute, ces personnes remplissent les formulaires dans la discussion de l'exécution. Ce qu'elles envoient est vérifié par rapport au schéma, puis enregistré. D'autres valeurs, comme l'ID d'une instance ou l'heure de la demande, [se remplissent sans elles](#values-nobody-types).
4. **Données collectées** affiche les enregistrements, une ligne par exécution.

## Enregistrer un schéma de données {#registering-a-data-schema}

Ouvrez **Schémas de données** dans la barre latérale d'administration, cliquez sur **+ Ajouter un schéma**, donnez-lui un nom et ajoutez ses champs.

| Pour chaque champ | |
|---|---|
| **Libellé** | Ce que voient les personnes, comme nom de colonne et dans les formulaires |
| **Clé** | Le nom du champ dans le schéma : lettres minuscules, chiffres et tirets bas, en commençant par une lettre. Les valeurs sont conservées sous ce nom ; si vous le changez plus tard, celles déjà collectées ne suivent pas |
| **Rempli par** | **Une personne, dans un formulaire** ; **Le résultat d'un outil** ; ou **L'heure d'envoi**. Voir [Les valeurs que personne ne saisit](#values-nobody-types) |
| **Type** | **Texte**, **Nombre**, **Oui / Non**, **Date**, ou **Choix** parmi les options que vous indiquez. Le résultat d'un outil peut aussi être **Date et heure** |
| **Obligatoire** | Si le formulaire peut être envoyé, ou la tâche terminée, sans ce champ. Une case **Oui / Non** laissée décochée vaut Non |

Tant qu'un modèle de tâche, la version publiée d'un workflow ou une exécution non terminée utilise le schéma, ses champs n'acceptent que les modifications sans effet sur eux. Toute autre modification est refusée avec une erreur à l'enregistrement.

| | |
|---|---|
| **Modifiable** | Le nom et la description du schéma ; les libellés et l'ordre des champs ; de nouvelles options pour un champ **Choix** ; rendre facultatif un champ **Obligatoire** ; de nouveaux champs non **Obligatoires**, et de nouveaux champs **L'heure d'envoi** |
| **Non modifiable** | La **Clé**, le **Type** et l'origine (**Rempli par**) d'un champ ; retirer un champ ou une option ; rendre un champ **Obligatoire** ; de nouveaux champs **Obligatoires**, et de nouveaux champs **Oui / Non** remplis par une personne |

Une tâche qui collecte tous les champs collecte aussitôt le nouveau. Une tâche dont les champs sont cochés le fait une fois que vous l'avez coché dans le modèle de tâche et que vous avez publié de nouveau le workflow. Pour toute autre modification, enregistrez un autre schéma et attribuez-le aux tâches. Les valeurs déjà collectées ne changent pas. Un schéma utilisé par un modèle de tâche, la version publiée d'un workflow, une exécution ou un enregistrement ne peut pas être supprimé.

:::warning
Ne collectez pas de mots de passe, de clés ni d'autres secrets de cette façon. Les valeurs sont conservées et affichées telles qu'elles ont été saisies. Utilisez les [Secrets](./secrets.md) pour les identifiants.
:::

## Faire collecter des données par une tâche {#having-a-task-collect-data}

Dites à l'agent de conception quoi collecter et auprès de qui, en générant le workflow ou dans sa [session de conception](./workflows.md#adjusting-the-task-templates) ; il connaît les schémas enregistrés. À la main, choisissez le schéma sous **Données à collecter** dans un modèle de tâche et cochez les champs que cette tâche collecte. Si aucun n'est coché, la tâche les collecte tous.

Plusieurs tâches peuvent partager un schéma. Elles remplissent alors **ensemble un seul enregistrement**, chacune pour ses propres champs :

| Tâche | Qui remplit son formulaire | Champs |
|---|---|---|
| Demander une instance | La personne qui a lancé l'exécution | Nom d'hôte, Taille |
| Commenter la demande | Un approbateur | Commentaire |
| Rendre compte du résultat | La personne qui a fait le travail | ID d'instance |

Un commentaire saisi ainsi est distinct de l'[approbation](./approvals.md) : la décision se prend toujours avec les boutons de l'approbation elle-même. Un workflow peut aussi utiliser plusieurs schémas ; chaque exécution conserve alors un enregistrement pour chacun.

## Les valeurs que personne ne saisit {#values-nobody-types}

| Rempli par | Ce qui se passe | Attribuez le champ à |
|---|---|---|
| **Le résultat d'un outil** | Une fois que la tâche a appelé son outil MCP, la valeur est copiée depuis la réponse : l'ID de l'instance lancée, par exemple. L'agent indique seulement où se trouve la valeur et ne peut pas la modifier. Seul compte le dernier appel effectué pour cette tâche, et il doit avoir réussi | Une tâche qui utilise l'outil |
| **L'heure d'envoi** | L'heure est enregistrée à l'envoi du formulaire de la tâche ou, dans une tâche sans formulaire, quand le résultat de son outil est enregistré. Une tâche qui n'a ni l'un ni l'autre reçoit l'heure à laquelle elle a été terminée | La tâche dont le moment compte, comme la demande ou le commentaire de l'approbateur |

Une tâche dont tous les champs viennent d'un outil ne demande rien à personne. Elle ne peut pas être terminée tant qu'une valeur **Obligatoire** manque. L'outil doit répondre par la valeur elle-même ou par un JSON qui la contient ; une valeur au milieu d'une phrase ne peut pas être copiée.

## Pendant l'exécution du workflow {#when-the-workflow-runs}

Le formulaire apparaît dans la discussion de l'exécution comme n'importe quel autre, adressé à la personne qui a lancé l'exécution ou à [quelqu'un d'autre](./workflow-executions.md#input-requests).

| | |
|---|---|
| **Une valeur ne correspond pas au schéma** | L'envoi est refusé avec un message qui nomme le champ, et le formulaire reste ouvert pour être corrigé |
| **Le formulaire n'a pas été envoyé** | La tâche ne peut pas être terminée. Elle peut toujours échouer ou être ignorée |
| **Le formulaire de la même tâche est envoyé de nouveau** | Les nouvelles valeurs remplacent les précédentes de cette tâche. Les champs des autres tâches ne changent pas |

## Parcourir les enregistrements {#browsing-the-records}

Ouvrez **Données collectées** dans la barre latérale d'administration et choisissez un **Schéma de données**. Chacun de ses champs est une colonne, et un tiret signale celui que personne n'a encore rempli : une exécution en cours s'affiche donc jusqu'où elle est arrivée.

- Dans le menu de l'en-tête, recherchez dans une colonne de texte ou choisissez une valeur d'une colonne de choix.
- Les actions de la ligne ouvrent l'enregistrement ou la discussion de l'exécution. L'enregistrement indique qui a saisi chaque valeur, ou de quel outil elle provient, quand et dans quelle tâche.

Vous voyez les enregistrements des exécutions que vous voyez dans [Exécutions de workflows](./workflow-executions.md) : un Administrateur, ceux de toutes ; les autres, ceux des exécutions qu'ils ont lancées, qu'ils approuvent ou pour lesquelles une saisie leur a été demandée. Les exécutions de test d'un brouillon ne sont pas incluses. Supprimer une exécution supprime ses enregistrements.
