"""Comandi per versioni, SSO e aggiornamenti."""

# Importa le librerie e i componenti necessari al modulo.
import json
from pathlib import Path

from .domain import FadError


# Comandi aggiuntivi riconosciuti dal terminale.
COMMANDS = {
    "versions",
    "version-restore",
    "update-check",
    "update-install",
    "update-rollback",
    "update-auto",
    "sso-login",
}


# Aggiunge al terminale i comandi per archivio, SSO e aggiornamenti.
def add_commands(sub):
    for name in sorted(COMMANDS):
        p = sub.add_parser(name)
        if name.startswith("version"):
            p.add_argument("--workspace", type=Path, required=True)
        if name.startswith("version"):
            p.add_argument("--resource-id", required=True)
        if name == "version-restore":
            p.add_argument("--number", type=int, required=True)
        if name.startswith("update"):
            from .updates import DEFAULT_REPOSITORY

            p.add_argument("--repository", default=DEFAULT_REPOSITORY)
            p.add_argument("--update-dir", type=Path)
        if name == "update-auto":
            p.add_argument("--enabled", choices=("yes", "no"), required=True)


# Esegue il comando aggiuntivo e restituisce un risultato stampabile.
def execute(args):
    result = None
    if args.command.startswith("version"):
        from .versions import list_versions, restore_version

        if args.command == "versions":
            result = list_versions(args.workspace, args.resource_id)
        else:
            # Operazione interamente locale: crea copie, senza modificare il manifest.
            result = restore_version(args.workspace, None, args.resource_id, args.number)
    elif args.command.startswith("update"):
        from .updates import Updater

        updater = Updater(args.update_dir, args.repository)
        if args.command == "update-auto":
            result = updater.automatic(args.enabled == "yes")
        elif args.command == "update-check":
            result = updater.check()
        elif args.command == "update-install":
            result = updater.stage()
        else:
            result = updater.rollback()
    elif args.command == "sso-login":
        from .sso import open_login

        result = {
            "browser_opened": open_login(),
            "next": "Dopo SSO/MFA esportare la sola sessione Moodle in JSON e usare scan/download --session-file.",
        }
    else:
        raise FadError("CONFIG", "Comando estensione non disponibile.")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0
