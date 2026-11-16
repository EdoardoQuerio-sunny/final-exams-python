"""Comandi per pianificazione, versioni, SSO e aggiornamenti."""

import json
from pathlib import Path

from .domain import FadError


COMMANDS = {"versions", "version-restore", "schedule-add", "schedule-list", "schedule-cancel",
            "schedule-run", "update-check", "update-install", "update-rollback", "update-auto",
            "sso-login"}


def add_commands(sub):
    for name in sorted(COMMANDS):
        p = sub.add_parser(name)
        if name.startswith("schedule") or name.startswith("version"):
            p.add_argument("--workspace", type=Path, required=True)
        if name.startswith("version"):
            p.add_argument("--resource-id", required=True)
        if name == "version-restore":
            p.add_argument("--number", type=int, required=True)
        if name == "schedule-add":
            p.add_argument("--at", required=True)
            p.add_argument("--interval", type=int, default=0, help="Secondi; 0 = una volta")
            p.add_argument("--course-id", type=int, action="append", default=[])
            p.add_argument("--workers", type=int, default=3)
            p.add_argument("--demo", action="store_true")
        if name == "schedule-cancel":
            p.add_argument("--job-id", required=True)
        if name == "schedule-run":
            p.add_argument("--watch", action="store_true", help="Mantieni il runner attivo")
        if name.startswith("update"):
            from .updates import DEFAULT_REPOSITORY

            p.add_argument("--repository", default=DEFAULT_REPOSITORY)
            p.add_argument("--update-dir", type=Path)
        if name == "update-auto":
            p.add_argument("--enabled", choices=("yes", "no"), required=True)


def execute(args):
    result = None
    if args.command.startswith("version"):
        from .versions import list_versions, restore_version

        if args.command == "versions":
            result = list_versions(args.workspace, args.resource_id)
        else:
            # Operazione interamente locale: crea copie, senza modificare il manifest.
            result = restore_version(args.workspace, None, args.resource_id, args.number)
    elif args.command.startswith("schedule"):
        from .scheduler import Scheduler

        scheduler = Scheduler(args.workspace)
        if args.command == "schedule-add":
            result = scheduler.add(args.at, interval=args.interval, courses=args.course_id,
                                   workers=args.workers, demo=args.demo)
        elif args.command == "schedule-list":
            result = scheduler.jobs()
        elif args.command == "schedule-cancel":
            scheduler.cancel(args.job_id)
            result = {"cancelled": True}
        else:
            def run(job):
                return scheduler.run_process(job, database=args.database, db_user=args.db_user,
                                             env_file=args.env_file)

            if args.watch:
                scheduler.serve(run)
                result = {"stopped": True}
            else:
                result = scheduler.run_due(run)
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

        result = {"browser_opened": open_login(), "next":
                  "Dopo SSO/MFA esportare la sola sessione Moodle in JSON e usare scan/download --session-file."}
    else:
        raise FadError("CONFIG", "Comando estensione non disponibile.")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0
