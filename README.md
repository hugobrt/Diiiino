# 🦖 Dino Bot

Bot Discord communautaire de la Dinocore : modération, tickets, giveaways, sondages, rôles,
salons vocaux temporaires, accueil, rappels, et un dashboard web réservé aux gestionnaires de serveur.

- [Commandes et permissions](docs/commandes.md)
- [Architecture, base de données et décisions](docs/architecture.md)
- [Passer de l'ancien bot à celui-ci](docs/migration.md)

## Technologies

Python 3.12, discord.py 2.7, PostgreSQL (SQLAlchemy 2 async, asyncpg, Alembic), aiohttp et Jinja2 pour
le web, pydantic-settings pour la configuration. Outils : uv, Ruff, mypy, pytest.

## Installation

Prérequis : [uv](https://docs.astral.sh/uv/) et une base PostgreSQL.

```bash
uv sync
cp .env.example .env    # puis le compléter
export DATABASE_URL=postgresql://utilisateur:motdepasse@localhost:5432/dino
uv run alembic upgrade head
uv run python -m dino
```

`alembic` lit `DATABASE_URL` dans l'environnement ; le bot lit aussi le fichier `.env`.

### Portail développeur Discord

1. **Bot > Privileged Gateway Intents** : activer « Server Members » et « Message Content ».
2. **Inviter le bot** avec les scopes `bot` et `applications.commands`, et ces permissions : voir les
   salons, envoyer des messages, intégrer des liens, lire l'historique, ajouter des réactions, gérer les
   messages, les salons, les rôles et les pseudos, expulser, bannir, exclure temporairement, et en vocal :
   se connecter, déplacer, rendre muet, mettre en sourdine. « Administrateur » n'est pas nécessaire.
3. Placer le rôle du bot **au-dessus** des rôles qu'il distribue.
4. Pour le dashboard : **OAuth2 > Redirects**, ajouter `<PUBLIC_URL>/callback`.

## Variables d'environnement

| Variable | Obligatoire | Rôle |
|---|---|---|
| `DISCORD_TOKEN` | oui | Token du bot |
| `DATABASE_URL` | oui | URL PostgreSQL (`postgres://` et `sslmode` acceptés) |
| `LOG_LEVEL` | non | `DEBUG`, `INFO` (défaut), `WARNING`, `ERROR` |
| `PORT` | non | Port web, 5000 par défaut ; fourni par Render |
| `PUBLIC_URL` | dashboard | Origine publique en https, sans chemin |
| `DISCORD_CLIENT_ID` | dashboard | OAuth2 > Client ID |
| `DISCORD_CLIENT_SECRET` | dashboard | OAuth2 > Client Secret |

Les trois variables du dashboard vont ensemble. Sans elles, seul `/healthz` est servi.

Les liens de `/social` et `/rs` se modifient dans `src/dino/data/links.toml`.

## Tests et qualité

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pip-audit
```

Les tests démarrent un vrai PostgreSQL embarqué et ne contactent jamais Discord. Pour utiliser une autre
base, définir `TEST_DATABASE_URL` : **elle est vidée à chaque test**.

## Déploiement sur Render

1. Pousser ce dossier à la racine d'un dépôt Git.
2. Render > **New > Blueprint**, choisir le dépôt : `render.yaml` crée le service et la base.
3. Renseigner les secrets demandés. Pour `PUBLIC_URL`, utiliser l'adresse `https://…onrender.com`.

**`render.yaml` utilise les offres gratuites, pour la phase de test uniquement.** Le service web s'endort après
15 minutes sans visite et la base expire après 30 jours, sans sauvegarde
([documentation](https://render.com/docs/free)). Avant la production, y mettre `plan: starter` pour le service
et `plan: basic-256mb` pour la base (offres payantes), et garder une seule instance.

Les migrations s'appliquent au démarrage. Pendant un déploiement, la nouvelle version attend l'arrêt de
l'ancienne avant de se connecter à Discord. Une migration doit donc rester compatible avec la version
précédente du code.

## Maintenance

- **Sauvegarde** : `pg_dump "$DATABASE_URL" -Fc -f dino.dump` (à faire avant chaque migration).
- **Restauration** : `pg_restore --clean --if-exists -d "$DATABASE_URL" dino.dump`. Cette commande
  remplace les données présentes.
- **Modifier le schéma** : éditer `database/models.py`, puis
  `uv run alembic revision --autogenerate -m "description"`, relire le fichier généré et lancer les tests.
- **Mettre à jour les dépendances** : `uv lock --upgrade`, puis tests et `pip-audit`.
- **Python 3.13 et plus** : non testé.

## Dépannage

| Symptôme | Cause |
|---|---|
| « Configuration invalide » | Variable absente ou mal formée ; son nom est affiché, jamais sa valeur |
| « DISCORD_TOKEN refusé » | Token erroné ou régénéré |
| « Active Server Members… » | Intents privilégiés désactivés dans le portail |
| « Une autre instance est active » | Normal pendant un déploiement ; sinon, un autre bot utilise la même base |
| « Ce panneau n'est plus valide » | Panneau de rôles antérieur à la refonte : le republier |
| « Une erreur interne… Référence » | Chercher la référence dans les logs |

## Licence

CC0 1.0, comme le projet d'origine.
