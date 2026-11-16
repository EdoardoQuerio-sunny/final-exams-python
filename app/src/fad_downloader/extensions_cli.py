"""Comandi per pianificazione, versioni, API Moodle e aggiornamenti."""

from dataclasses import asdict
from getpass import getpass
import json
from pathlib import Path

from .domain import FadError


COMMANDS = {"versions", "version-restore", "schedule-add", "schedule-list", "schedule-cancel",
            "schedule-run", "update-check", "update-install", "update-rollback", "update-auto",
            "sso-login", "api-info", "api-call", "upload"}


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
        if name in {"api-info", "api-call", "upload"}:
            p.add_argument("--token-file", type=Path,
                           help="File di testo privato con il token; altrimenti richiesta mascherata")
        if name == "api-call":
            p.add_argument("--function", required=True)
            p.add_argument("--params", default="{}", help="Oggetto JSON senza credenziali")
            p.add_argument("--trust-read-adapter", action="store_true",
                           help="Dichiara esplicitamente che la funzione plugin è di sola lettura")
        if name == "upload":
            p.add_argument("--assignment-id", type=int, required=True)
            p.add_argument("files", nargs="+", type=Path)
            p.add_argument("--confirm-upload", action="store_true")
            p.add_argument("--submit", action="store_true", help="Richiedi anche la consegna finale")
            p.add_argument("--accept-statement", action="store_true")


def api_token(path=None):
    if path:
        path = Path(path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise FadError("PATH", "File token non valido.")
        if __import__("os").name == "posix" and path.stat().st_mode & 0o077:
            raise FadError("PATH", "Proteggere il file token con permessi 600.")
        return path.read_text(encoding="utf-8").strip()
    return getpass("Token API Moodle (non salvato): ")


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
        from .moodle_api import MoodleAPI

        api = MoodleAPI(api_token(args.token_file))
        try:
            api.connect()
            if args.command == "api-info":
                result = {"functions": sorted(api.functions), "account": api.account.key}
            elif args.command == "api-call":
                try:
                    params = json.loads(args.params)
                    if not isinstance(params, dict):
                        raise ValueError
                except ValueError:
                    raise FadError("CONFIG", "--params deve essere un oggetto JSON.") from None
                if args.trust_read_adapter:
                    api.register_adapter(args.function)
                result = api.call(args.function, params)
            else:
                upload_plan = api.prepare_upload(args.assignment_id, args.files)
                if not args.confirm_upload:
                    result = {"preview": asdict(upload_plan), "warning":
                              "Il salvataggio sostituisce i file della consegna e può già valere come consegna. "
                              "Rieseguire con --confirm-upload per inviare; --submit richiede anche la finalizzazione."}
                    result["preview"].pop("paths")
                else:
                    result = api.upload(upload_plan, confirmed=True, submit=args.submit,
                                        accept_statement=args.accept_statement)
        finally:
            api.close()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0
