# Architecture

Un seul processus asyncio fait tourner le bot et le serveur web.

```text
src/dino/
├── __main__.py   démarrage, signaux, code de sortie
├── config.py     variables d'environnement validées
├── core/         client Discord, autorisations, erreurs, logs, validation de texte
├── cogs/         commandes et événements Discord
├── views/        boutons et formulaires
├── services/     règles métier et accès aux données
├── tasks/        échéances (giveaways, sondages, rappels)
├── database/     modèles, connexion, migrations
├── web/          sonde de santé, dashboard, connexion Discord
├── tools/        import des anciens fichiers JSON
└── data/         liens de /social et /rs
```

`cogs`, `views` et `web` appellent `services`, qui appelle `database`.

## Décisions

| Décision | Raison |
|---|---|
| PostgreSQL | Le disque de Render est effacé à chaque déploiement ; la base ne l'est pas. |
| Pas de couche « repositories » | Les fonctions de `services` sont courtes et déjà isolées de Discord. |
| Pas de Redis | Une seule instance ; les limites de débit tiennent en mémoire. |
| Verrou consultatif PostgreSQL | Deux instances se chevauchent pendant un déploiement Render ; sans lui, tout serait traité deux fois. Il exige une connexion directe, sans PgBouncer en mode transaction. |
| Table unique `activities` | Giveaways, sondages, rappels et événements partagent échéance, reprise et participants. |
| Gagnant enregistré avant l'annonce | Une reprise après erreur ne refait pas le tirage. |
| Dashboard sans JavaScript | La politique CSP peut interdire tout script. |
| OAuth2 limité à `identify` | Les droits sont lus en direct dans l'état du bot, donc retirés immédiatement. |
| Rôles enregistrés en base | Un bouton ne suffit plus à obtenir un rôle ; les panneaux d'avant la refonte sont neutralisés. |
| mypy plutôt que Pyright | Pur Python : fonctionne partout sans bibliothèque système supplémentaire. |

## Échéances

Toutes les 5 secondes, le planificateur réserve les activités échues. En cas d'échec, il réessaie avec un
délai croissant, 5 fois au plus. Une activité interrompue par un arrêt brutal est reprise après 5 minutes ;
son annonce peut alors, rarement, être envoyée deux fois.

## Base de données

| Table | Contenu |
|---|---|
| `guild_settings` | Message d'accueil |
| `warnings` | Avertissements, par serveur |
| `channel_locks` | Réglage d'un salon avant `/mod lock` |
| `afk_statuses` | Absences, par serveur, et pseudo d'origine |
| `custom_commands` | Commandes `!` |
| `tickets` | Tickets ; un index unique partiel limite à un ouvert par membre |
| `panel_roles` | Rôles auto-attribuables autorisés |
| `temp_voice_channels` | Salons vocaux temporaires et propriétaires |
| `activities`, `participants` | Giveaways, sondages, rappels, événements |
| `web_sessions` | Sessions du dashboard (empreinte du jeton, 12 h) |
| `audit_log` | Actions de modération et du dashboard |

`audit_log`, `activities` et les tickets fermés ne sont pas purgés automatiquement.

## Services externes

- **Discord** : passerelle, API et OAuth2. Le jeton OAuth2 n'est pas conservé.
- Le bot ne télécharge jamais les images fournies : Discord s'en charge.

## Limites connues

- Le captcha du règlement ne freine que les robots simples.
- Le statut choisi par `/status` revient à sa valeur par défaut au redémarrage.
- `/snipe` garde un message par salon en mémoire, consultable pendant 10 minutes.
- Au démarrage, discord.py signale que PyNaCl et davey sont absents. C'est voulu : ils ne servent qu'à
  diffuser du son, ce que le bot ne fait pas. Les salons vocaux temporaires n'en dépendent pas.
