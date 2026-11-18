"""CLI senza import di Tkinter; l'avvio senza sottocomandi apre la GUI."""

# Importa le librerie e i componenti necessari al modulo.
import argparse
from getpass import getpass
import json
from pathlib import Path
import sys
from threading import Event

from . import __version__
from .domain import FadError, Limits, Naming
from .services import Downloader, load_settings, plan, verify
from .storage import SafeRoot
from .observability import configure, event, failure, monitored


# Definisce i comandi e gli argomenti accettati dal terminale.
def parser():
    p = argparse.ArgumentParser(description="FAD Downloader 0.3.0 - GNU/Linux")
    p.add_argument("--database", type=Path, help="File SQLite degli utenti e dei BLOB")
    p.add_argument("--db-user", help="Utente del database (distinto dall'account FAD)")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    p.add_argument("--log-dir", type=Path, help="Directory dei log JSON a rotazione")
    p.add_argument("--no-log", action="store_true", help="Disabilita i log su file")
    p.add_argument("--env-file", type=Path, help="File .env alternativo (prima del sottocomando)")
    p.add_argument("--demo", action="store_true", help="GUI con dati sintetici offline")
    p.add_argument("--file-limit", type=int, help="Limite file in byte")
    p.add_argument("--run-limit", type=int, help="Limite totale in byte")
    sub = p.add_subparsers(dest="command")
    from .extensions_cli import add_commands

    add_commands(sub)
    for name in (
        "scan",
        "plan",
        "download",
        "verify",
        "report",
        "catalog",
        "backup",
        "restore",
        "recovery",
        "user-add",
        "db-history",
        "report-pdf",
        "restore-blob",
        "db-import",
    ):
        command = sub.add_parser(name)
        command.add_argument("--workspace", type=Path)
        if name in {"db-history", "report-pdf", "restore-blob", "db-import"}:
            command.add_argument("--demo", action="store_true")
        if name == "user-add":
            command.add_argument("name", help="Nome del nuovo utente ordinario DB")
        if name in {"report-pdf", "restore-blob"}:
            command.add_argument("--output", type=Path, required=True)
        if name == "restore-blob":
            command.add_argument("--object-id", type=int, required=True)
        if name in {"scan", "plan", "download"}:
            command.add_argument(
                "--session-file", type=Path, help="Sessione Moodle JSON da browser SSO"
            )
            command.add_argument("--demo", action="store_true")
            command.add_argument("--username")
            command.add_argument("--course-id", type=int, action="append")
            command.add_argument(
                "--resource-id",
                action="append",
                help="ID dell'oggetto scelto, ripetibile (vedere scan/plan)",
            )
            command.add_argument("--type", choices=("all", "materials", "quizzes"), default="all")
            command.add_argument("--non-interactive", action="store_true")
        if name == "download":
            command.add_argument("--workers", type=int, default=3)
            command.add_argument(
                "--resume-files", action=argparse.BooleanOptionalAction, default=True
            )
            command.add_argument(
                "--keep-versions", action=argparse.BooleanOptionalAction, default=True
            )
            command.add_argument("--dry-run", action="store_true")
            command.add_argument(
                "--resume", action="store_true", help="Recupera il piano interrotto"
            )
            command.add_argument(
                "--copy-conflicts",
                action="store_true",
                help="Pianifica copie alternative dei conflitti",
            )
        if name == "restore":
            command.add_argument(
                "--backup", required=True, help="Percorso .fad/backups/... da ripristinare"
            )
    return p


# Prepara configurazione e log, poi esegue il comando richiesto.
def main(argv=None):
    args = parser().parse_args(argv)
    try:
        path = configure(args.log_level, args.log_dir, enabled=not args.no_log)
    except FadError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if path:
        print("Log: " + str(path), file=sys.stderr)
    event("app.start", command=args.command or "gui", demo=args.demo)
    result = _execute(args)
    event("app.exit", code=str(result))
    return result


# Filtra il catalogo usando gli identificativi e i tipi richiesti dall'utente.
def _select_resources(resources, args):
    matching = []
    for resource in resources:
        if args.course_id and resource.course_id not in args.course_id:
            continue
        is_quiz = resource.kind == "quiz_review"
        if args.type == "materials" and is_quiz:
            continue
        if args.type == "quizzes" and not is_quiz:
            continue
        matching.append(resource)

    if not args.resource_id:
        return matching
    selected = set(args.resource_id)
    available = {resource.id for resource in matching}
    if selected - available:
        raise FadError("CONFIG", "Oggetto non presente nei corsi e nel tipo selezionati.")
    if args.command == "download" and (args.resume or args.copy_conflicts):
        raise FadError("CONFIG", "--resource-id non è combinabile con --resume o --copy-conflicts.")
    return [resource for resource in matching if resource.id in selected]


# Collega ogni comando al servizio che svolge l'operazione.
@monitored("app.execute")
def _execute(args):
    if not args.command:
        from .gui import launch

        return launch(args.demo, args.env_file, args.database)
    client = None
    cancel = Event()
    archive, db_session = None, None
    try:
        from .extensions_cli import COMMANDS, execute

        if args.command in COMMANDS:
            return execute(args)
        from .database import Archive

        if args.command in {
            "user-add",
            "db-history",
            "report-pdf",
            "restore-blob",
            "db-import",
        } or (args.command == "download" and not args.dry_run):
            archive = Archive(args.database, demo=getattr(args, "demo", False))
            if args.command == "user-add":
                password = getpass("Password nuovo utente DB: ")
                if password != getpass("Ripeti password: "):
                    raise FadError("USER", "Le password non coincidono.")
                archive.register(args.name, password)
                password = None
                print("Utente ordinario DB creato.")
                return 0
            if getattr(args, "demo", False):
                db_session = archive.demo_session()
                if args.db_user and args.db_user != "studente1":
                    archive.logout(db_session)
                    db_session = archive.login(
                        args.db_user,
                        "DemoStudente2!"
                        if args.db_user == "studente2"
                        else getpass("Password utente DB: "),
                    )
            else:
                import os

                scheduled_password = (
                    os.environ.get("FAD_DB_PASSWORD")
                    if getattr(args, "non_interactive", False)
                    else None
                )
                if getattr(args, "non_interactive", False) and not (
                    args.db_user and scheduled_password
                ):
                    raise FadError(
                        "AUTH_REQUIRED",
                        "L'archivio richiede un login utente DB interattivo; usare la GUI o omettere --non-interactive.",
                    )
                username = args.db_user or input("Utente DB: ").strip()
                db_session = archive.login(
                    username, scheduled_password or getpass("Password utente DB: ")
                )
                scheduled_password = None
            if args.command == "db-history":
                print(json.dumps(archive.history(db_session), ensure_ascii=False, indent=2))
                return 0
            if args.command == "report-pdf":
                from .pdf_reports import export_user_report

                print(export_user_report(archive, db_session, args.output))
                return 0
            if args.command == "restore-blob":
                archive.restore(db_session, args.object_id, args.output)
                print("BLOB ripristinato.")
                return 0
            if args.command == "db-import":
                if args.workspace is None:
                    raise FadError(
                        "CONFIG", "Specificare --workspace per importare i download esistenti."
                    )
                result = archive.import_workspace(db_session, args.workspace)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 3 if result["failed"] else 0
        from .state import (
            backup_state,
            load_catalog,
            load_pending,
            preferences,
            recovery_inventory,
            restore_state,
            save_catalog,
        )

        config = preferences() if args.command in {"scan", "plan", "download"} else {}
        if args.workspace is None:
            if db_session:
                args.workspace = (
                    Path.home()
                    / ("FAD-demo" if getattr(args, "demo", False) else "FAD")
                    / "utenti"
                    / str(db_session.user_id)
                )
            else:
                args.workspace = (
                    Path.home() / "FAD-demo"
                    if getattr(args, "demo", False)
                    else Path(config.get("workspace", Path.home() / "FAD"))
                )
        limits_data = dict(config.get("limits", {}))
        if args.file_limit is not None:
            limits_data["file_bytes"] = args.file_limit
        if args.run_limit is not None:
            limits_data["run_bytes"] = args.run_limit
        limits = Limits(**limits_data)
        if args.command in {"catalog", "backup", "restore", "recovery"}:
            if args.command == "catalog":
                catalog, changes = load_catalog(args.workspace)

                # Prepara i dati mostrati dal comando senza includere gli URL autenticati.
                sections = []
                for section in catalog.sections:
                    sections.append(
                        {
                            "id": section.id,
                            "course_id": section.course_id,
                            "name": section.name,
                            "index": section.index,
                            "available": section.available,
                        }
                    )
                result = {
                    "courses": [{"id": c.id, "name": c.name} for c in catalog.courses],
                    "resources": [
                        {"id": r.id, "name": r.name, "kind": r.kind} for r in catalog.resources
                    ],
                    "warnings": catalog.warnings,
                    "sections": sections,
                    "changes": changes,
                }
            elif args.command == "backup":
                result = {"backup": backup_state(args.workspace)}
            elif args.command == "restore":
                result = {"restored": restore_state(args.workspace, args.backup)}
            else:
                result = recovery_inventory(args.workspace)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "verify":
            result = verify(args.workspace)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 3 if result["issues"] else 0
        if args.command == "report":
            result = SafeRoot(args.workspace).json(".fad/report.json")
            if result is None:
                raise FadError("STATE", "Nessun report presente.")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.demo:
            from .demo import DEMO_ACCOUNT, DemoHttp, catalog

            account, client, found = DEMO_ACCOUNT, DemoHttp(cancel), catalog()
        else:
            from .moodle import Moodle
            from .network import HttpClient

            from .env_config import read_credentials, save_credentials

            env_username, env_password = read_credentials(args.env_file)
            username = args.username or env_username
            if not username and not args.non_interactive and not args.session_file:
                username = input("Username: ").strip()
            password = env_password if username == env_username else None
            if not password and not args.non_interactive and not args.session_file:
                password = getpass("Password: ")
            if not args.session_file and (not username or not password):
                raise FadError(
                    "AUTH_REQUIRED",
                    "Credenziali richieste: compilare .env oppure usare il login interattivo.",
                )
            client = HttpClient(cancel, limits)
            moodle = Moodle(client)
            if args.session_file:
                from .sso import import_session

                account = import_session(client, args.session_file)
                moodle.account = account
                moodle.sesskey = client.sso_sesskey
            else:
                account = moodle.login(username, password)
            try:
                if not args.session_file:
                    save_credentials(username, password, args.env_file)
            except (FadError, OSError):
                print("Accesso riuscito, ma credenziali non salvate nel .env.", file=sys.stderr)
            password = None

            # Invia al terminale il progresso della scansione.
            def show_scan_message(message):
                print(message, file=sys.stderr)

            found = moodle.scan(show_scan_message)
        resources = _select_resources(found.resources, args)
        naming, mapping = load_settings(args.workspace)
        if not (args.workspace / ".fad/settings.json").exists():
            naming = Naming(**config.get("naming", {}))
        tasks = plan(resources, args.workspace, account, naming or Naming(), mapping)
        if args.command == "download" and args.resume:
            tasks = load_pending(args.workspace, account)
        if args.command == "download" and args.copy_conflicts:
            from .services import alternate_tasks

            tasks = alternate_tasks(args.workspace, account)
        if args.command == "scan":
            save_catalog(args.workspace, account, found)
        if args.command != "download" or args.dry_run:
            # Nessun URL autenticato serializzato; l'anteprima non salva file.
            task_preview = []
            for task in tasks:
                task_preview.append(
                    {
                        "id": task.resource.id,
                        "name": task.resource.name,
                        "type": task.resource.kind,
                        "path": task.relative,
                    }
                )
            sections = []
            for section in found.sections:
                sections.append(
                    {
                        "id": section.id,
                        "course_id": section.course_id,
                        "name": section.name,
                        "available": section.available,
                    }
                )

            # Stampa l'anteprima strutturata per poterla leggere anche da altri strumenti.
            print(
                json.dumps(
                    {
                        "courses": [{"id": c.id, "name": c.name} for c in found.courses],
                        "tasks": task_preview,
                        "warnings": found.warnings,
                        "sections": sections,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 3 if found.warnings and not args.demo else 0
        if not tasks:
            raise FadError("CONFIG", "Nessuna risorsa selezionata.")
        save_catalog(args.workspace, account, found)

        # Ripete il login quando il download segnala una sessione scaduta.
        def reauthenticate():
            new_username, new_password = read_credentials(args.env_file)
            if new_username != username:
                new_password = None
            if not new_password:
                raise FadError(
                    "AUTH_REQUIRED", "Nuovo accesso manuale richiesto; piano conservato."
                )
            try:
                return moodle.login(username, new_password)
            finally:
                new_password = None

        result = Downloader(
            client,
            account,
            None if args.demo or args.session_file else reauthenticate,
            archive,
            db_session,
            workers=args.workers,
            resume_files=args.resume_files,
            keep_versions=args.keep_versions,
        ).run(tasks, args.workspace)
        for warning in found.warnings:
            print(("Demo: " if args.demo else "Scansione incompleta: ") + warning, file=sys.stderr)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return (
            3
            if (found.warnings and not args.demo)
            or any(
                x["status"] not in {"scaricato", "aggiornato", "invariato"}
                for x in result["results"]
            )
            else 0
        )
    except KeyboardInterrupt:
        event("app.interrupted")
        cancel.set()
        return 130
    except FadError as exc:
        failure("app.failed", exc)
        print(f"{exc.code}: {exc}", file=sys.stderr)
        if exc.code == "AUTH_REQUIRED":
            return 4
        if exc.code == "CONFIG":
            return 2
        return 1
    except OSError as exc:
        failure("app.filesystem_failed", exc)
        print("Errore filesystem: controllare percorso, permessi e spazio.", file=sys.stderr)
        return 1
    finally:
        if client:
            client.close()
        if archive and db_session:
            archive.logout(db_session)


# Avvia lo script solo quando viene eseguito direttamente.
if __name__ == "__main__":
    raise SystemExit(main())
