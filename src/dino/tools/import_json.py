"""Import des fichiers de l'ancien bot : python -m dino.tools.import_json DOSSIER [--dry-run]

Lit config.json et commands.json sans les modifier. Les données déjà en base sont conservées.
afk.json n'est pas repris : il n'indique pas le serveur concerné.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dino.config import normalize_database_url
from dino.core.errors import UserError
from dino.core.text import BLURPLE
from dino.database.engine import Database
from dino.services import guilds


@dataclass
class Report:
    imported: int = 0
    skipped: list[str] = field(default_factory=list)


def _read(path: Path) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} : format inattendu")
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


async def import_directory(db: Database, directory: Path, *, dry_run: bool) -> Report:
    report = Report()
    for guild_id, config in _read(directory / "config.json").items():
        label = f"accueil du serveur {guild_id}"
        try:
            if await guilds.get_settings(db, int(guild_id)) is not None:
                report.skipped.append(f"{label} : déjà en base")
                continue
            channel = config.get("welcome_channel")
            if not dry_run:
                await guilds.save_welcome(
                    db,
                    int(guild_id),
                    int(str(channel)) if channel else None,
                    str(config.get("welcome_message") or ""),
                    str(config.get("welcome_image") or ""),
                )
            report.imported += 1
        except (UserError, ValueError) as error:
            report.skipped.append(f"{label} : {error}")

    for guild_id, commands in _read(directory / "commands.json").items():
        for raw_name, command in commands.items():
            label = f"commande !{raw_name} du serveur {guild_id}"
            try:
                if not isinstance(command, dict):
                    raise ValueError("format inattendu")
                name = guilds.normalize_command_name(raw_name)
                if await guilds.get_command(db, int(guild_id), name) is not None:
                    report.skipped.append(f"{label} : déjà en base")
                    continue
                if not dry_run:
                    values = [str(command.get(key) or "") for key in ("title", "description", "color")]
                    await guilds.save_command(
                        db, int(guild_id), name, values[0], values[1], values[2] or f"#{BLURPLE:06X}"
                    )
                report.imported += 1
            except (UserError, ValueError) as error:
                report.skipped.append(f"{label} : {error}")
    return report


async def _main(directory: Path, dry_run: bool) -> None:
    db = Database(normalize_database_url(os.environ["DATABASE_URL"]))
    try:
        report = await import_directory(db, directory, dry_run=dry_run)
    finally:
        await db.close()
    print(f"{'À importer' if dry_run else 'Importés'} : {report.imported}")
    for line in report.skipped:
        print(f"Ignoré : {line}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args()
    asyncio.run(_main(arguments.directory, arguments.dry_run))
