# Passer de l'ancien bot à celui-ci

1. **Récupérer les données** du service actuel avant tout redéploiement : `config.json` et `commands.json`.
   Les avertissements, giveaways et événements de l'ancien bot n'étaient pas enregistrés : ils ne sont pas
   récupérables.
2. **Régénérer le token** du bot dans le portail développeur.
3. **Vérifier les rôles** : l'ancien dashboard était ouvert à tous. Chercher dans les logs d'audit Discord
   des rôles attribués par le bot et des panneaux que personne n'a publiés.
4. **Essayer** la nouvelle version avec un autre bot, sur un serveur de test.
5. **Préparer la base**, puis importer. L'import ne remplace jamais une donnée existante :

   ```bash
   uv run alembic upgrade head
   uv run python -m dino.tools.import_json DOSSIER --dry-run
   uv run python -m dino.tools.import_json DOSSIER
   ```

6. **Passer `render.yaml` en offres payantes** (valeurs indiquées en tête du fichier).
7. **Arrêter l'ancien service**, puis démarrer le nouveau.
8. **Republier les panneaux de rôles et le règlement** (`/role-setup`, `/reglement` ou le dashboard). Les
   anciens restent inactifs tant que leur rôle n'a pas été proposé à nouveau. Les panneaux de tickets et de
   salons vocaux continuent de fonctionner.

## Ce qui change

- `/mod kick`, `ban`, `clear`, `lock`, `unlock` et `slowmode` exigent chacune leur propre permission.
- `/snipe` est réservé aux modérateurs et `/status` au propriétaire du bot.
- Fermer un ticket : auteur ou staff, avec confirmation.
- Avertissements et absences sont propres à chaque serveur ; `/mod unwarn` est nouveau.
- Les images doivent être en https et les couleurs au format `#RRGGBB`.
- `/social` indique « pas encore configuré » tant que `links.toml` contient les liens d'exemple commentés.

**Retour en arrière** : l'ancien dossier `Diiiino-main` n'a pas été modifié. Ne pas remettre en ligne son
dashboard.
