"""Pannello estensioni: GUI per trasferimenti, API, SSO, versioni e rilascio."""

from datetime import datetime, timezone
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .domain import FadError
from .state import config_root
from .storage import SafeRoot


def options():
    path = config_root()
    result = SafeRoot(path).json("extensions.json", {}) if path.exists() else {}
    workers = result.get("workers", 3)
    if type(workers) is not int or not 1 <= workers <= 8:
        raise FadError("CONFIG", "Parallelismo salvato non valido.")
    return {"workers": workers, "resume_files": bool(result.get("resume_files", True)),
            "keep_versions": bool(result.get("keep_versions", True))}


def show(app):
    if app.future and not app.future.done():
        app.status.set("Attendi il completamento dell'operazione corrente.")
        return
    dialog = tk.Toplevel(app.window)
    dialog.title("Trasferimenti, automazioni e integrazioni")
    dialog.geometry("850x700")
    notebook = ttk.Notebook(dialog)
    notebook.pack(fill="both", expand=True, padx=12, pady=12)
    api = [None]

    def tab(title):
        frame = ttk.Frame(notebook, padding=16)
        notebook.add(frame, text=title)
        return frame

    def label(frame, text):
        ttk.Label(frame, text=text, wraplength=740, justify="left").pack(anchor="w", pady=6)

    def button(frame, text, action):
        def safe():
            try:
                action()
            except (FadError, OSError, ValueError) as exc:
                messagebox.showerror("Operazione non disponibile", str(exc), parent=dialog)
        ttk.Button(frame, text=text, command=safe).pack(anchor="w", pady=5)

    output = tk.Text(dialog, height=9, wrap="word", state="disabled")
    output.pack(fill="x", padx=12, pady=8)

    def display(value):
        if not dialog.winfo_exists():
            return
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("end", json.dumps(value, ensure_ascii=False, indent=2, default=str))
        output.configure(state="disabled")

    def require_api():
        if api[0] is None:
            raise FadError("AUTH_REQUIRED", "Connetti prima il token nella scheda Moodle.")
        if app.account and api[0].account.key != app.account.key:
            raise FadError("ACCOUNT", "Il token API appartiene a un account diverso dal login FAD corrente.")
        return api[0]

    transfers = tab("Download")
    values = options()
    workers = tk.IntVar(value=values["workers"])
    resume = tk.BooleanVar(value=values["resume_files"])
    history = tk.BooleanVar(value=values["keep_versions"])
    label(transfers, "Download simultanei (1–8). Le impostazioni si applicano alle nuove operazioni.")
    ttk.Spinbox(transfers, from_=1, to=8, textvariable=workers, width=6).pack(anchor="w")
    ttk.Checkbutton(transfers, text="Riprendi file interrotti quando il server espone un ETag forte",
                    variable=resume).pack(anchor="w", pady=8)
    ttk.Checkbutton(transfers, text="Conserva tutte le versioni locali (nessuna scadenza automatica)",
                    variable=history).pack(anchor="w", pady=8)

    def save():
        data = {"workers": workers.get(), "resume_files": resume.get(), "keep_versions": history.get()}
        if not 1 <= data["workers"] <= 8:
            raise FadError("CONFIG", "Scegli da 1 a 8 download.")
        root = SafeRoot(config_root(), create=True)
        with root.lock():
            root.write_json("extensions.json", data)
        display({"saved": data})
    button(transfers, "Salva opzioni download", save)
    label(transfers, "Lo storico conserva file e allegati deduplicati. Occupa spazio senza un limite automatico.")

    versions = tab("Versioni")
    label(versions, "Seleziona una risorsa nella finestra principale, poi mostra o ripristina una versione.")

    def resource():
        selected = app.selected()
        if len(selected) != 1:
            raise FadError("CONFIG", "Seleziona una sola risorsa nella finestra principale.")
        return selected[0]

    def list_history():
        from .versions import list_versions

        rid, workspace = resource().id, Path(app.workspace.get())
        app.start(lambda: list_versions(workspace, rid), display)

    def restore():
        from .versions import restore_version

        rid, workspace, account = resource().id, Path(app.workspace.get()), app.account
        number = simpledialog.askinteger("Versione", "Numero della versione (a partire da 1)",
                                         minvalue=1, parent=dialog)
        if number:
            app.start(lambda: restore_version(workspace, account, rid, number), display)
    button(versions, "Mostra versioni", list_history)
    button(versions, "Ripristina come copia separata", restore)

    moodle = tab("Moodle / SSO")
    label(moodle, "SSO/MFA si svolge nel browser. Importa solo il cookie MoodleSession esportato in JSON "
          "(name, value, domain, secure). Il file contiene un segreto: proteggilo e rimuovilo dopo l'importazione.")
    from .sso import open_login

    button(moodle, "Apri login nel browser", open_login)

    def import_browser():
        from .sso import import_session
        from .network import HttpClient
        from .moodle import Moodle

        path = filedialog.askopenfilename(parent=dialog, filetypes=[("Sessione JSON", "*.json")])
        if not path:
            return
        client = HttpClient(app.cancel, app.limits)

        def work():
            try:
                return import_session(client, path)
            except Exception:
                client.close()
                raise

        def connected(account):
            if app.client:
                app.client.close()
            app.client, app.account, app.demo = client, account, False
            app.moodle = Moodle(client)
            app.moodle.account = account
            app.moodle.sesskey = client.sso_sesskey
            app.sso_session = True
            app.logged_in((account, "SSO"))
            display({"session_imported": True})
        app.start(work, connected)
    button(moodle, "Importa sessione browser", import_browser)
    label(moodle, "Il token API è separato dal login browser. Servono web service abilitati dal sito "
          "e permessi per le funzioni desiderate. Il token resta solo in memoria.")

    def connect():
        from .moodle_api import MoodleAPI

        token = simpledialog.askstring("Token Moodle", "Token del servizio Moodle:", show="•", parent=dialog)
        if not token:
            return
        candidate = MoodleAPI(token, app.cancel, app.limits)

        def work():
            try:
                candidate.connect()
                return sorted(candidate.functions)
            except Exception:
                candidate.close()
                raise

        def connected(functions):
            if api[0]:
                api[0].close()
            api[0] = candidate
            display({"user_id": candidate.account.user_id, "functions": functions})
        app.start(work, connected)
    button(moodle, "Connetti token API e mostra funzioni", connect)

    def plugin():
        client = require_api()
        function = simpledialog.askstring("Adapter plugin", "Nome della funzione API di lettura:", parent=dialog)
        if not function:
            return
        params = simpledialog.askstring("Parametri", "Parametri JSON:", initialvalue="{}", parent=dialog)
        if params is None:
            return
        values = json.loads(params)
        if not isinstance(values, dict):
            raise FadError("CONFIG", "I parametri devono essere un oggetto JSON.")
        if not messagebox.askyesno("Adapter di lettura", "Confermi che questa funzione del plugin è di sola lettura?",
                                   parent=dialog):
            return
        client.register_adapter(function)
        app.start(lambda: client.call(function, values), display)
    button(moodle, "Esegui adapter plugin di lettura", plugin)

    uploads = tab("Upload compiti")
    label(uploads, "Carica i compiti disponibili per il token connesso e scegli quello da aggiornare. "
          "Il salvataggio sostituisce l'insieme dei file della consegna; per alcuni compiti vale già come consegna.")
    assignment = tk.StringVar()
    assignment_ids = {}
    choices = ttk.Combobox(uploads, textvariable=assignment, state="readonly", width=75)
    choices.pack(anchor="w")

    def load_assignments():
        client = require_api()

        def loaded(result):
            assignment_ids.clear()
            for course in result.get("courses", []):
                for item in course.get("assignments", []):
                    title = f"{course.get('fullname', 'Corso')} — {item.get('name', 'Compito')}"
                    if title in assignment_ids:
                        title += f" ({item['id']})"
                    assignment_ids[title] = item["id"]
            choices.configure(values=list(assignment_ids))
            assignment.set(next(iter(assignment_ids), ""))
            display({"compiti_disponibili": len(assignment_ids)})
        app.start(lambda: client.call("mod_assign_get_assignments"), loaded)
    button(uploads, "Carica compiti disponibili", load_assignments)
    finalize = tk.BooleanVar(value=False)
    statement = tk.BooleanVar(value=False)
    ttk.Checkbutton(uploads, text="Richiedi anche la consegna finale", variable=finalize).pack(anchor="w")
    ttk.Checkbutton(uploads, text="Accetto la dichiarazione di originalità richiesta dal compito",
                    variable=statement).pack(anchor="w", pady=5)

    def upload():
        client = require_api()
        assignment_id = assignment_ids.get(assignment.get())
        if assignment_id is None:
            raise FadError("CONFIG", "Carica l'elenco e seleziona un compito.")
        paths = filedialog.askopenfilenames(parent=dialog)
        if not paths:
            return
        submit, accept = finalize.get(), statement.get()

        def preview(plan):
            summary = plan.assignment_name + "\n" + "\n".join(f"{name} — {size} byte" for name, size, _ in plan.files)
            if messagebox.askyesno("Invio alla FAD", f"Compito {assignment_id}\n{summary}\n\n"
                                   "Sostituire i file remoti con questi file? Il salvataggio può già valere come consegna."
                                   + ("\nÈ richiesta anche la consegna finale." if submit else ""), parent=dialog):
                app.start(lambda: client.upload(plan, confirmed=True, submit=submit,
                                                accept_statement=accept), display)
        app.start(lambda: client.prepare_upload(assignment_id, paths), preview)
    button(uploads, "Seleziona file, controlla e invia…", upload)

    schedules = tab("Pianificazione")
    label(schedules, "Scadenza ISO con fuso. Il runner GUI funziona finché l'app resta aperta; "
          "per un processo dedicato usa schedule-run --watch. Richiede accesso FAD e DB.")
    due = tk.StringVar(value=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    interval = tk.StringVar(value="0")
    ttk.Entry(schedules, textvariable=due, width=45).pack(anchor="w")
    label(schedules, "Ripetizione in secondi (0 = una volta)")
    ttk.Entry(schedules, textvariable=interval, width=15).pack(anchor="w")

    def scheduler():
        from .scheduler import Scheduler

        return Scheduler(Path(app.workspace.get()))

    button(schedules, "Aggiungi download di tutti i corsi", lambda: display(scheduler().add(
        due.get(), interval=int(interval.get()), workers=options()["workers"], demo=app.demo)))
    button(schedules, "Mostra job", lambda: display(scheduler().jobs()))

    def cancel_job():
        job = simpledialog.askstring("Annulla job", "ID del job:", parent=dialog)
        if job:
            scheduler().cancel(job)
            display({"cancelled": job})
    button(schedules, "Disattiva job", cancel_job)
    button(schedules, "Esegui job scaduti", lambda: run_scheduled(app, display))
    runner = tk.BooleanVar(value=getattr(app, "schedule_enabled", False))
    ttk.Checkbutton(schedules, text="Esegui automaticamente i job mentre l'app è aperta", variable=runner,
                    command=lambda: setattr(app, "schedule_enabled", runner.get())).pack(anchor="w", pady=8)

    updates = tab("Aggiornamenti")
    from .updates import DEFAULT_REPOSITORY, Updater

    repository = tk.StringVar(value=DEFAULT_REPOSITORY)
    label(updates, "Repository GitHub Releases. La wheel deve includere un digest SHA256 pubblicato da GitHub. "
          "L'installazione viene preparata separatamente e si attiva al prossimo avvio tramite fad-launch.")
    ttk.Entry(updates, textvariable=repository, width=55).pack(anchor="w")
    button(updates, "Controlla release", lambda: app.start(Updater(repository=repository.get()).check, display))
    button(updates, "Prepara aggiornamento verificato", lambda: app.start(
        Updater(repository=repository.get()).stage, display))
    button(updates, "Torna alla versione precedente", lambda: display(Updater().rollback()))
    button(updates, "Abilita aggiornamenti automatici in fad-launch", lambda: display(
        Updater(repository=repository.get()).automatic(True)))
    button(updates, "Disabilita aggiornamenti automatici", lambda: display(Updater().automatic(False)))

    def close():
        if app.future and not app.future.done():
            messagebox.showinfo("Operazione in corso", "Attendi o annulla l'operazione dalla finestra principale.",
                                parent=dialog)
            return
        if api[0]:
            api[0].close()
        dialog.destroy()
    dialog.protocol("WM_DELETE_WINDOW", close)


def run_scheduled(app, finish=None):
    from .demo import catalog
    from .scheduler import Scheduler
    from .services import Downloader, plan

    workspace, naming, mapping = Path(app.workspace.get()), app.naming(), dict(app.mapping)
    scheduler = Scheduler(workspace)
    client, account, archive, session = app.client, app.account, app.archive, app.db_session
    demo, moodle = app.demo, app.moodle
    transfer_options = options()

    def execute(job):
        if not client or not account or not session or job["demo"] != demo:
            return 4
        found = catalog() if demo else moodle.scan(app.emit, app.emit)
        resources = [r for r in found.resources if not job["courses"] or r.course_id in job["courses"]]
        tasks = plan(resources, workspace, account, naming, mapping)
        settings = dict(transfer_options, workers=job["workers"])
        result = Downloader(client, account, archive=archive, user_session=session,
                            **settings).run(tasks, workspace, app.emit)
        return 3 if result["partial"] or found.warnings and not demo else 0

    app.start(lambda: scheduler.run_due(execute), finish or (lambda result: app.status.set(
        "Pianificazione: " + str(len(result)) + " job elaborati.")))


def tick(app):
    if app.closing:
        return
    if getattr(app, "schedule_enabled", False) and not (app.future and not app.future.done()):
        try:
            run_scheduled(app)
        except (FadError, OSError):
            app.status.set("Pianificazione non disponibile: controlla workspace e accessi.")
    app.window.after(10000, lambda: tick(app))
