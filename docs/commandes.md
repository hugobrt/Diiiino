# Commandes et permissions

Toutes les commandes s'utilisent sur un serveur. Le bot revérifie chaque permission lui-même, quels que
soient les réglages d'intégration du serveur.

| Commande | Permission |
|---|---|
| `/mod kick`, `/mod ban` | Expulser / Bannir, et rôle supérieur à la cible |
| `/mod mute`, `/mod warn` | Exclure temporairement, et rôle supérieur à la cible |
| `/mod warnings`, `/mod unwarn` | Exclure temporairement |
| `/mod clear`, `/snipe` | Gérer les messages |
| `/mod lock`, `/mod unlock`, `/mod slowmode` | Gérer les salons |
| `/say`, `/embed`, `/hld`, `/giveaway` | Administrateur |
| `/ticket-setup`, `/role-setup`, `/reglement`, `/voice-setup` | Administrateur |
| `/status` | Propriétaire du bot |
| `/ping`, `/serverinfo`, `/userinfo`, `/avatar`, `/dino`, `/bv` | Tous |
| `/sondage`, `/rappel`, `/afk`, `/social`, `/rs` | Tous |
| `!commande` | Tous ; créées depuis le dashboard |

Discord masque tout le groupe `/mod` aux membres sans « Exclure temporairement ». Un modérateur qui n'a
que « Bannir » doit donc aussi recevoir cette permission, ou l'accès via Paramètres > Intégrations.

## Limites

- `/rappel` : 25 en attente par personne, un an maximum.
- `/sondage` : 5 en cours par personne, 30 jours maximum.
- `/giveaway` : 30 jours maximum.
- Un ticket ouvert et un salon vocal temporaire par personne et par serveur.
- 100 commandes personnalisées par serveur.

## Boutons

- **Rôles et règlement** : le rôle doit avoir été proposé par un administrateur. Il est revérifié à chaque
  clic et refusé s'il porte une permission sensible ou se trouve au-dessus du bot.
- **Fermeture d'un ticket** : son auteur ou « Gérer le serveur ». Le salon est supprimé, sans archive.
- **Salon vocal** : son propriétaire uniquement.

## Dashboard

Il faut « Gérer le serveur », vérifié à chaque page et à chaque action. Seuls les salons où la personne
peut elle-même écrire sont proposés. Les panneaux de rôles exigent aussi « Gérer les rôles ».

## Automatismes

- Suppression des invitations Discord, y compris ajoutées en modifiant un message. Les personnes pouvant
  gérer les messages en sont exemptées.
- Message d'accueil configurable (`{user}`, `{server}`, `{count}`).
