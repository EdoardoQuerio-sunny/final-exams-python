"""Interfaccia italiana Tkinter. Tutte le operazioni lente passano dal worker."""

# Importa le librerie e i componenti necessari al modulo.
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import webbrowser
from .observability import event, failure, span

from .demo import DEMO_ACCOUNT, DemoHttp, catalog as demo_catalog
from .domain import Catalog, Course, FadError, Limits, Naming
from .database import Archive
from .state import (
    backup_state,
    find_downloaded_collection,
    load_downloaded_catalog,
    load_catalog,
    load_pending,
    preferences,
    recovery_inventory,
    restore_state,
    save_catalog,
    save_preferences,
)
from .moodle import Moodle
from .network import HttpClient
from .theme import apply_theme, style_text
from .services import Downloader, load_settings, plan, save_settings


# Coordina la finestra, lo stato locale e le operazioni in background.
class App:
    # Prepara lo stato dell'interfaccia, la coda messaggi e il thread di lavoro.
    def __init__(self, window, demo=False, env_file=None, database=None):
        self.window, self.demo = window, demo
        from .env_config import default_env_path

        self.env_file = (Path(env_file) if env_file is not None else default_env_path()).absolute()

        # Un solo thread esegue le operazioni lente della finestra. La coda passa
        # i messaggi al thread principale, che è l'unico a poter modificare Tkinter.
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fad")
        self.messages = Queue(maxsize=200)

        # Event permette al pulsante Annulla di avvisare il lavoro in corso.
        self.cancel = Event()
        self.future = None
        self.finish = None
        self.closing = False
        self.client = None
        self.moodle = None
        self.account = None
        self.sso_session = False
        self.catalog = Catalog()
        self.nodes = {}
        self.local_view = False
        self.mapping = {}
        self.changes = {}
        self.limits = Limits()
        self.login_username = ""
        self.tasks = []
        self.plan_revision = 0
        self.last_failed = set()

        # Il database mantiene una sessione distinta dall'accesso alla FAD.
        self.archive = Archive(database, demo=demo)
        self.db_session = self.archive.demo_session() if demo else None
        self.db_dialogs = []
        self.db_login_dialog = None
        self.db_login_register = False
        self.db_label = tk.StringVar(
            value="Utente DB: " + (self.db_session.username if self.db_session else "nessuno")
        )
        self.buttons = []

        # Prepara i widget e le variabili Tkinter usate dai campi della finestra.
        window.title("FAD Downloader 0.3.0" + (" - Demo offline" if demo else ""))
        window.geometry("1220x860")
        window.minsize(1050, 740)
        apply_theme(window)
        self.username, self.password = tk.StringVar(), tk.StringVar()
        self.login_status = tk.StringVar(value="Inserisci le credenziali e premi Accedi.")
        self.login_pending = False
        if not demo:
            from .env_config import read_credentials

            try:
                username, password = read_credentials(self.env_file)
                self.username.set(username)
                self.password.set(password)
            except FadError:
                pass
        self.workspace = tk.StringVar(value=str(Path.home() / ("FAD-demo" if demo else "FAD")))
        self.search, self.type = tk.StringVar(), tk.StringVar(value="Tutti")
        self.course_template = tk.StringVar(value="{course_id}_{course_name}")
        self.section_template = tk.StringVar(value="{section_name}")
        self.materials, self.quizzes = tk.StringVar(value="Materiali"), tk.StringVar(value="Test")
        self.activity_template = tk.StringVar(value="{activity_id}_{activity_name}")
        if not demo:
            try:
                config = preferences()
                self.workspace.set(config.get("workspace", self.workspace.get()))
                self.limits = Limits(**config.get("limits", {}))
                defaults, self.mapping = load_settings(Path(self.workspace.get()))
                if not (Path(self.workspace.get()) / ".fad/settings.json").exists():
                    defaults = Naming(**config.get("naming", {}))
                for variable, key in (
                    (self.course_template, "course"),
                    (self.section_template, "section"),
                    (self.materials, "materials"),
                    (self.quizzes, "quizzes"),
                    (self.activity_template, "activity"),
                ):
                    variable.set(asdict(defaults)[key])
            except (FadError, TypeError, OSError):
                pass
        self.status = tk.StringVar(
            value="Demo offline" if demo else "Accedi alla FAD oppure apri una raccolta locale."
        )
        self.build()

        # Invalida il piano quando l'utente cambia un'impostazione delle destinazioni.
        def on_plan_change(*event):
            self.invalidate()

        # Aggiorna gli elementi visibili dopo una modifica ai filtri.
        def on_filter_change(*event):
            self.populate()

        for var in (
            self.workspace,
            self.course_template,
            self.section_template,
            self.materials,
            self.quizzes,
            self.activity_template,
        ):
            var.trace_add("write", on_plan_change)
        self.search.trace_add("write", on_filter_change)
        self.type.trace_add("write", on_filter_change)
        self.tree.bind("<<TreeviewSelect>>", on_plan_change)
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.after(100, self.poll)
        if demo:
            self.client, self.account = DemoHttp(self.cancel), DEMO_ACCOUNT
            self.scanned(demo_catalog())
        self.update_account_buttons()
        if not demo:
            window.after_idle(self.restore_downloaded_collection)

    # Carica in background i materiali già presenti nei file locali o nel database.
    def restore_downloaded_collection(self, search_other_collections=True):
        if self.future or self.closing:
            return
        workspace = Path(self.workspace.get())
        fallback = Path.home() / "FAD"
        session = self.db_session

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            if search_other_collections:
                found = find_downloaded_collection(workspace, fallback)
            elif (workspace / ".fad/manifest.json").is_file():
                catalog, changes = load_downloaded_catalog(workspace)
                found = (workspace, catalog, changes) if catalog.resources else None
            else:
                found = None
            archived = self.archive.downloaded_catalog(session)
            if found is None and not archived.resources:
                return None
            if found is None:
                try:
                    cached, _ = load_catalog(workspace)
                except (FadError, OSError):
                    cached = Catalog()
                archived_ids = {r.id for r in archived.resources}
                cached.resources = [r for r in cached.resources if r.id in archived_ids]
                found = (workspace, cached, {})
            selected, catalog, changes = found
            resources = {r.id: r for r in catalog.resources}
            courses = {c.id: c for c in catalog.courses}
            course_names = {c.name: c.id for c in catalog.courses}
            for resource in archived.resources:
                if resource.id in resources:
                    continue
                if resource.course not in course_names:
                    course_id = max(courses, default=0) + 1
                    courses[course_id] = Course(course_id, resource.course, "")
                    course_names[resource.course] = course_id
                resources[resource.id] = replace(resource, course_id=course_names[resource.course])
            used_courses = {r.course_id for r in resources.values()}
            used_sections = {(r.course_id, r.section_id) for r in resources.values()}
            catalog = Catalog(
                [c for key, c in courses.items() if key in used_courses],
                list(resources.values()),
                sections=[s for s in catalog.sections if (s.course_id, s.id) in used_sections],
            )
            changes["archived"] = [r.id for r in archived.resources]
            try:
                _, mapping = load_settings(selected)
            except (FadError, OSError):
                mapping = {}
            return selected, catalog, changes, mapping

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(found):
            if found is None:
                return
            selected, catalog, changes, mapping = found
            self.workspace.set(str(selected))
            self.mapping = mapping
            self.catalog, self.changes, self.local_view = catalog, changes, True
            self.populate()
            self.status.set(
                f"{len(catalog.resources)} materiali già scaricati. "
                "Raccolta locale aperta; premi «Scansiona FAD» per aggiornarla dopo il login."
            )

        previous_status = self.status.get()
        self.start(work, finish)
        self.status.set(previous_status)

    # Mostra nei pulsanti il nome dell'utente DB e dell'account FAD connessi.
    def update_account_buttons(self):
        db_name = self.db_session.username if self.db_session else ""
        fad_name = ""
        if self.account:
            fad_name = (
                getattr(self.client, "sso_username", self.account.user_id)
                if self.sso_session
                else self.login_username or "Demo"
            )
        self.section_buttons["Utenti database SQLite"].configure(
            text="DB: " + db_name if db_name else "Utenti database SQLite"
        )
        self.db_login_button.configure(text="DB: " + db_name if db_name else "Accedi DB")
        self.section_buttons["Accesso FAD"].configure(
            text="Moodle: " + fad_name if fad_name else "Accesso FAD"
        )
        self.fad_login_button.configure(text="Moodle: " + fad_name if fad_name else "Accedi")

    # Registra un pulsante tra i controlli da disabilitare durante le operazioni.
    def button(self, parent, text, command):
        button = ttk.Button(
            parent,
            text=text,
            command=command,
            style="Primary.TButton" if text in {"Scarica", "Accedi"} else "TButton",
        )
        button.pack(side="left", padx=3, pady=3)
        self.buttons.append(button)
        return button

    # Costruisce le sezioni della finestra e collega i comandi dell'interfaccia.
    def build(self):
        shell = ttk.Frame(self.window, padding=24)
        shell.pack(fill="both", expand=True)
        header = ttk.Frame(shell)
        header.pack(fill="x", pady=(0, 20))
        ttk.Label(header, text="FAD Downloader", style="Title.TLabel").pack(side="left")
        ttk.Label(
            header,
            text="DEMO OFFLINE" if self.demo else "IL TUO ARCHIVIO DIDATTICO",
            style="Badge.TLabel",
        ).pack(side="right")
        ttk.Label(
            shell,
            text="Corsi, materiali e test. Tutto nel tuo spazio di studio.",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(0, 18))
        menu = ttk.Frame(shell)
        menu.pack(fill="x", pady=(0, 24))
        self.section_popups = {}
        self.section_buttons = {}

        # Crea una sezione di impostazioni e il relativo pulsante di apertura.
        def section(title):
            popup = tk.Toplevel(self.window)
            popup.withdraw()
            popup.title(title)
            popup.transient(self.window)
            popup.overrideredirect(True)
            popup.configure(highlightthickness=1, highlightbackground="#D8E2ED")
            popup.resizable(True, False)
            popup.protocol("WM_DELETE_WINDOW", popup.withdraw)
            popup.bind("<Escape>", lambda _: popup.withdraw())
            self.section_popups[title] = popup

            # Posiziona il pannello sotto il pulsante che lo ha aperto.
            def position(event=None):
                if event is not None and event.widget is not self.window:
                    return
                if popup.state() == "withdrawn":
                    return
                x = trigger.winfo_rootx()
                y = trigger.winfo_rooty() + trigger.winfo_height() + 6
                width = popup.winfo_reqwidth()
                x = max(0, min(x, popup.winfo_screenwidth() - width - 12))
                popup.geometry(f"+{x}+{y}")

            # Apre il pannello scelto e chiude gli altri pannelli del menu.
            def show():
                if popup.state() != "withdrawn":
                    popup.withdraw()
                    return
                for other in self.section_popups.values():
                    other.withdraw()
                popup.deiconify()
                popup.update_idletasks()
                position()
                popup.lift()
                popup.focus_set()

            trigger = ttk.Button(menu, text=title, command=show)
            self.section_buttons[title] = trigger
            trigger.pack(side="left", padx=3)
            self.window.bind("<Configure>", position, add="+")

            # Nasconde il pannello quando il clic arriva da un altro widget.
            def dismiss(event):
                if event.widget is not trigger:
                    popup.withdraw()

            self.window.bind("<Button-1>", dismiss, add="+")
            self.window.bind("<Escape>", lambda _: popup.withdraw(), add="+")
            self.window.bind(
                "<Unmap>", lambda e: popup.withdraw() if e.widget is self.window else None, add="+"
            )
            return popup

        # Riunisce accesso DB e operazioni sull'archivio nella stessa sezione.
        users = ttk.LabelFrame(
            section("Utenti database SQLite"), text="Utenti database SQLite", padding=10
        )
        users.pack(fill="both", expand=True, padx=20, pady=20)
        ttk.Label(users, textvariable=self.db_label, style="Badge.TLabel").pack(
            anchor="w", pady=(8, 16)
        )
        user_access = ttk.Frame(users)
        user_access.pack(anchor="w")
        self.db_login_button = self.button(user_access, "Accedi DB", lambda: self.db_login(False))
        self.button(user_access, "Registra utente DB", lambda: self.db_login(True))
        self.button(user_access, "Esci DB", self.db_logout)
        archive_actions = ttk.Frame(users)
        archive_actions.pack(anchor="w", pady=(8, 0))
        self.button(archive_actions, "Archivio BLOB", self.db_history)
        self.button(archive_actions, "Report PDF", self.db_pdf)
        self.button(archive_actions, "Importa workspace", self.db_import)

        # Crea il modulo FAD con campi credenziali e stato del login.
        login = ttk.LabelFrame(section("Accesso FAD"), text="Accesso FAD", padding=10)
        login.pack(fill="both", expand=True, padx=20, pady=20)
        for label, variable, masked in (
            ("Username", self.username, False),
            ("Password", self.password, True),
        ):
            ttk.Label(login, text=label).pack(anchor="w", pady=(12, 6))
            ttk.Entry(login, textvariable=variable, show="•" if masked else "", width=46).pack(
                fill="x"
            )
        ttk.Label(login, text="Salvataggio automatico in .env", style="Subtitle.TLabel").pack(
            anchor="w", pady=12
        )
        login_actions = ttk.Frame(login)
        login_actions.pack(fill="x")
        self.fad_login_button = self.button(login_actions, "Accedi", self.login)
        self.button(login_actions, "Carica .env", self.reload_credentials)
        session_actions = ttk.Frame(login)
        session_actions.pack(fill="x", pady=(8, 0))
        self.button(session_actions, "Esci account", self.logout)
        self.button(session_actions, "Dimentica password", self.forget)
        ttk.Label(login, textvariable=self.login_status, wraplength=420, justify="left").pack(
            anchor="w", pady=(12, 0)
        )

        # Riunisce directory di destinazione e modelli dei nomi delle cartelle.
        paths = ttk.LabelFrame(
            section("Cartelle e nomenclatura"), text="Cartelle e nomenclatura", padding=10
        )
        paths.pack(fill="both", expand=True, padx=20, pady=20)
        row = ttk.Frame(paths)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.workspace).pack(side="left", fill="x", expand=True)
        self.button(row, "Sfoglia", self.browse)
        self.button(row, "Carica impostazioni", self.read_settings)
        self.button(row, "Salva impostazioni", self.write_settings)
        grid = ttk.Frame(paths)
        grid.pack(fill="x", pady=4)
        for column, (label, var) in enumerate(
            (
                ("Corso", self.course_template),
                ("Sezione", self.section_template),
                ("Materiali", self.materials),
                ("Test", self.quizzes),
                ("Attività", self.activity_template),
            )
        ):
            ttk.Label(grid, text=label).grid(row=0, column=column, sticky="w")
            ttk.Entry(grid, textvariable=var).grid(row=1, column=column, sticky="ew", padx=3)
            grid.columnconfigure(column, weight=1)
        ttk.Label(
            paths,
            text="Segnaposto: {course_id}, {course_name}, {section_index}, {section_name}, {activity_id}, {activity_name}, {quiz_id}, {attempt_id}.",
        ).pack(anchor="w")

        # Collega ricerca, filtri e scansione alla raccolta mostrata nell'albero.
        actions = ttk.Frame(shell)
        ttk.Label(shell, text="La tua raccolta", style="Section.TLabel").pack(
            anchor="w", pady=(0, 12)
        )
        actions.pack(fill="x")
        self.button(actions, "Scansiona FAD", self.scan)
        self.button(actions, "Seleziona tutto", self.select_all)
        self.button(actions, "Associa cartella", self.map_course)
        self.button(actions, "Limiti", self.edit_limits)
        ttk.Label(actions, text="Cerca").pack(side="left", padx=5)
        ttk.Entry(actions, textvariable=self.search, width=20).pack(side="left")
        ttk.Combobox(
            actions,
            textvariable=self.type,
            values=("Tutti", "Materiali", "Test"),
            state="readonly",
            width=12,
        ).pack(side="left", padx=5)

        # Le schede mantengono separati catalogo, anteprima dei percorsi e messaggi.
        notebook = ttk.Notebook(shell)
        notebook.pack(fill="both", expand=True, pady=6)
        catalog_frame = ttk.Frame(notebook)
        notebook.add(catalog_frame, text="Corsi e contenuti")
        self.tree = ttk.Treeview(catalog_frame, columns=("type",), selectmode="extended")
        self.tree.heading("#0", text="Corsi, sezioni e attività")
        self.tree.heading("type", text="Tipo")
        self.tree.column("type", width=190, stretch=False)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(catalog_frame, command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.preview = tk.Text(notebook, wrap="word", state="disabled", font=("TkFixedFont", 10))
        notebook.add(self.preview, text="Anteprima destinazioni")
        self.log = tk.Text(notebook, wrap="word", state="disabled")
        style_text(self.preview)
        style_text(self.log)
        notebook.add(self.log, text="Messaggi e report")

        # Aggiunge i comandi operativi e il progresso del lavoro in corso.
        controls = ttk.Frame(shell)
        controls.pack(fill="x", pady=(12, 4))
        self.button(controls, "Scarica", self.download)
        self.button(controls, "Estensioni", self.extensions)
        ttk.Button(controls, text="Annulla", command=self.cancel_work).pack(side="left", padx=3)
        self.button(controls, "Verifica file", self.verify_files)
        ttk.Label(
            controls, text="Nessuna selezione? Scarica l’intera raccolta.", style="Subtitle.TLabel"
        ).pack(side="right", padx=8)
        self.progress = ttk.Progressbar(shell, mode="indeterminate")
        self.progress.pack(fill="x", pady=6)
        ttk.Label(shell, textvariable=self.status, style="Subtitle.TLabel", wraplength=1100).pack(
            anchor="w", pady=(6, 0)
        )

    # Raccoglie i modelli di nomi e cartelle impostati dall'utente.
    def naming(self):
        return Naming(
            self.course_template.get(),
            self.section_template.get(),
            self.materials.get(),
            self.quizzes.get(),
            self.activity_template.get(),
        )

    # Scarta il piano precedente quando cambiano selezione o impostazioni.
    def invalidate(self):
        self.tasks = []
        self.plan_revision += 1

    # Invia i messaggi del thread di lavoro alla coda letta dall'interfaccia.
    def emit(self, text):
        # Il thread di lavoro non aspetta se la coda di avanzamento è piena.
        # Il risultato finale resta disponibile nel Future letto da poll.
        try:
            self.messages.put_nowait(text)
        except Full:
            pass  # Solo progresso sacrificabile; risultati terminali arrivano dal Future.

    # Aggiunge un messaggio al riquadro, limitando il numero di righe conservate.
    def append(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 500:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    # Invia il lavoro al thread secondario per lasciare reattiva la finestra.
    def start(self, function, finish):
        if self.future:
            return
        self.cancel.clear()
        self.finish = finish
        event("gui.worker_submitted")

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            with span("gui.worker"):
                return function()

        # submit restituisce subito un Future. poll ne leggerà il risultato e
        # chiamerà finish dal thread principale quando il lavoro sarà terminato.
        self.future = self.pool.submit(work)
        for button in self.buttons:
            button.configure(state="disabled")
        self.progress.start(15)
        self.status.set("Operazione in corso…")

    # Legge la coda e aggiorna i widget solo dal thread principale di Tkinter.
    def poll(self):
        # Legge pochi messaggi per volta per lasciare spazio agli altri eventi della GUI.
        for _ in range(50):
            try:
                text = self.messages.get_nowait()
            except Empty:
                break
            if isinstance(text, Catalog):
                self.catalog = text
                self.populate()
            else:
                self.append(text)
                self.status.set(text)

        # Il risultato finale viene applicato soltanto quando il thread ha terminato.
        if self.future and self.future.done():
            future, finish = self.future, self.finish
            self.future = None
            self.progress.stop()
            for button in self.buttons:
                button.configure(state="normal")
            try:
                value = future.result()
                if not self.closing:
                    finish(value)
            except FadError as exc:
                if self.login_pending:
                    self.login_pending = False
                    self.login_status.set("Accesso non riuscito: " + str(exc))
                failure("gui.operation_failed", exc)
                self.status.set(str(exc))
                self.append(f"{exc.code}: {exc}")
                if exc.code == "AUTH_REQUIRED":
                    self.append(
                        "Il piano è conservato: accedi allo stesso account e premi Recupera piano."
                    )
            except Exception as exc:
                if self.login_pending:
                    self.login_pending = False
                    self.login_status.set(
                        "Accesso non completato. Riprova o controlla la connessione."
                    )
                failure("gui.unexpected_error", exc)
                self.status.set(
                    "Operazione non completata. Controllare configurazione, spazio e compatibilità Moodle."
                )
                self.append("Errore inatteso. Nessuna credenziale è stata scritta nei log.")

        # Prima di distruggere la finestra chiude client e sessioni ancora aperti.
        if self.closing and not self.future:
            if self.client:
                self.client.close()
            if self.db_session:
                try:
                    self.archive.logout(self.db_session)
                except FadError as exc:
                    failure("db.logout_failed", exc)
            self.pool.shutdown(wait=False)
            self.window.destroy()
            return

        # after riprogramma il controllo senza bloccare il ciclo degli eventi Tkinter.
        self.window.after(100, self.poll)

    # Legge le credenziali e avvia la verifica dell'accesso alla FAD.
    def login(self):
        if self.future:
            return
        if self.demo:
            self.status.set(
                "Modalità demo offline: avvia senza --demo per accedere alla FAD reale."
            )
            return
        username, password = (
            self.username.get().strip(),
            self.password.get(),
        )
        try:
            from .env_config import read_credentials, save_credentials

            env_username, env_password = read_credentials(self.env_file)
        except FadError as exc:
            self.status.set(str(exc))
            self.login_status.set(str(exc))
            return
        username = username or env_username
        if not password and username == env_username:
            password = env_password
        env_password = None
        if not username:
            self.status.set("Inserisci lo username.")
            self.login_status.set("Inserisci lo username.")
            return
        self.invalidate()
        if not self.local_view:
            self.catalog = Catalog()
            self.populate()
        self.account = None

        self.update_account_buttons()

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            nonlocal password
            if self.client:
                self.client.close()
            if not password:
                raise FadError("AUTH_REQUIRED", "Password richiesta.")
            self.client = HttpClient(self.cancel, self.limits)
            self.moodle = Moodle(self.client)
            try:
                account = self.moodle.login(username, password)
                try:
                    save_credentials(username, password, self.env_file)
                except (FadError, OSError):
                    self.emit(
                        "Accesso riuscito, ma credenziali non salvate nel .env. Controlla percorso e permessi."
                    )
                return account, username
            finally:
                password = None

        self.login_pending = True
        self.start(work, self.logged_in)
        self.login_status.set("Accesso in corso…")
        self.status.set("Accesso FAD in corso…")

    # Mostra l'esito del login e chiude la finestra di accesso completato.
    def logged_in(self, value):
        self.login_pending = False
        self.login_status.set("Accesso riuscito.")
        account, self.login_username = value
        self.sso_session = self.login_username == "SSO"
        self.account, self.demo = account, False
        self.update_account_buttons()
        self.append("Accesso FAD riuscito.")
        self.status.set("Accesso riuscito. Premi «Scansiona FAD» per caricare i corsi.")
        self.section_popups["Accesso FAD"].withdraw()

    # Chiude la sessione FAD e aggiorna lo stato dell'interfaccia.
    def logout(self):
        if self.moodle:
            moodle = self.moodle

            # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
            def work():
                try:
                    moodle.logout()
                    return True
                except FadError:
                    return False

            # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
            def finish(remote):
                self.clear_session()
                if not remote:
                    self.status.set("Sessione locale chiusa; logout remoto non confermato.")

            self.start(work, finish)
            return
        self.clear_session()

    # Rimuove dallo stato corrente i dati della sessione FAD.
    def clear_session(self):
        self.local_view = False
        self.sso_session = False
        if self.client:
            self.client.close()
        self.account, self.moodle, self.client = None, None, None
        self.password.set("")
        self.catalog, self.mapping = Catalog(), {}
        self.changes = {}
        self.login_username = ""
        self.update_account_buttons()
        self.populate()
        self.status.set("Sessione locale chiusa.")

    # Elimina le credenziali memorizzate su richiesta dell'utente.
    def forget(self):
        if self.demo:
            self.status.set("La demo non modifica le credenziali salvate.")
            return
        from .env_config import save_credentials

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(_):
            self.username.set("")
            self.password.set("")
            self.status.set("Credenziali eliminate dal file .env.")

        self.start(lambda: save_credentials("", "", self.env_file), finish)

    # Ricarica i campi di accesso dal file .env.
    def reload_credentials(self):
        from .env_config import read_credentials

        try:
            username, password = read_credentials(self.env_file)
        except FadError as exc:
            self.status.set(str(exc))
            return
        self.username.set(username)
        self.password.set(password)
        self.status.set("Credenziali caricate dal .env; premi Accedi.")

    # Avvia la scansione richiesta dal pulsante e pubblica il progresso nella coda.
    def scan(self):
        if not self.account:
            self.status.set("Accedi prima di scansionare.")
            return
        workspace, account = Path(self.workspace.get()), self.account

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            catalog = demo_catalog() if self.demo else self.moodle.scan(self.emit, self.emit)
            changes = save_catalog(workspace, account, catalog)
            return catalog, changes

        self.start(work, self.scanned)

    # Visualizza il catalogo ottenuto e le modifiche rispetto alla raccolta precedente.
    def scanned(self, catalog):
        self.local_view = False
        if isinstance(catalog, tuple):
            catalog, self.changes = catalog
        self.catalog = catalog
        self.populate()
        for warning in catalog.warnings:
            self.append(warning)
        if self.changes.get("not_seen"):
            self.append(
                f"Risorse non rilevate: {len(self.changes['not_seen'])}. Le copie locali vengono conservate."
            )
        self.status.set(
            f"{len(catalog.courses)} corsi, {len(catalog.sections)} sezioni, {len(catalog.resources)} risorse. Seleziona i contenuti e genera l'anteprima."
        )

    # Ricostruisce l'albero di corsi, sezioni e risorse applicando i filtri scelti.
    def populate(self):
        self.invalidate()
        self.tree.delete(*self.tree.get_children())
        self.nodes = {}
        search, mode = self.search.get().casefold(), self.type.get()
        if mode == "Tutti":
            for course in self.catalog.courses:
                if not search or search in course.name.casefold():
                    self.tree.insert(
                        "", "end", iid="course:" + str(course.id), text=course.name, open=True
                    )
            courses = {c.id: c for c in self.catalog.courses}
            for section in self.catalog.sections:
                course = courses.get(section.course_id)
                if not course or (search and search not in (course.name + section.name).casefold()):
                    continue
                parent = "course:" + str(section.course_id)
                if not self.tree.exists(parent):
                    self.tree.insert("", "end", iid=parent, text=course.name, open=True)
                self.tree.insert(
                    parent,
                    "end",
                    iid=parent + ":section:" + section.id,
                    text=section.name,
                    values=("Sezione" if section.available else "Non disponibile",),
                    open=True,
                )
        for resource in self.catalog.resources:
            if (
                search
                and search not in (resource.name + resource.course + resource.section).casefold()
            ):
                continue
            if mode != "Tutti" and (resource.kind == "quiz_review") != (mode == "Test"):
                continue
            course_id = "course:" + str(resource.course_id)
            section_id = (
                course_id + ":section:" + resource.section_id
                if resource.section_id
                else course_id + ":" + resource.section
            )
            if not self.tree.exists(course_id):
                self.tree.insert("", "end", iid=course_id, text=resource.course, open=True)
            if not self.tree.exists(section_id):
                self.tree.insert(course_id, "end", iid=section_id, text=resource.section, open=True)

            # Mostra prima le informazioni utili per recuperare il materiale.
            # Una copia nel DB può essere disponibile anche se manca il file locale.
            archived = resource.id in self.changes.get("archived", [])
            missing = resource.id in self.changes.get("missing", [])
            downloaded = resource.id in self.changes.get("downloaded", [])
            if archived and (missing or not downloaded):
                suffix = " · archiviato nel DB"
            elif missing:
                suffix = " · file locale mancante"
            elif downloaded:
                suffix = " · scaricato"
            elif resource.id in self.changes.get("new", []):
                suffix = " · nuovo"
            elif resource.id in self.changes.get("changed", []):
                suffix = " · aggiornato"
            else:
                suffix = ""

            self.tree.insert(
                section_id,
                "end",
                iid=resource.id,
                text=resource.name,
                values=(resource.kind + suffix,),
            )
            self.nodes[resource.id] = resource

    # Raccoglie le risorse selezionate anche quando viene scelto un intero corso.
    def selected(self):
        ids = set()

        # Visita i nodi selezionati dell'albero per raccogliere le risorse discendenti.
        def walk(node):
            if node in self.nodes:
                ids.add(node)
            for child in self.tree.get_children(node):
                walk(child)

        for node in self.tree.selection():
            walk(node)
        return [r for r in self.catalog.resources if r.id in ids]

    # Seleziona tutti gli elementi visibili nell'albero.
    def select_all(self):
        self.tree.selection_set(self.tree.get_children())

    # Permette di scegliere la cartella della raccolta locale.
    def browse(self):
        selected = filedialog.askdirectory(title="Directory di lavoro")
        if selected:
            self.workspace.set(selected)

    # Associa il corso selezionato a una cartella scelta dall'utente.
    def map_course(self):
        selected = self.selected()
        if not selected:
            self.status.set("Seleziona un corso o una sua attività.")
            return
        course_id = str(selected[0].course_id)
        folder = simpledialog.askstring(
            "Associazione corso",
            "Cartella relativa per " + selected[0].course,
            initialvalue=self.mapping.get(course_id, ""),
        )
        if folder:
            from .storage import components

            try:
                components(folder)
            except FadError as exc:
                self.status.set(str(exc))
                return
            self.mapping[course_id] = folder
            self.invalidate()
            self.status.set("Associazione aggiornata; salva le impostazioni per conservarla.")

    # Carica le impostazioni della raccolta nella finestra.
    def read_settings(self):
        workspace = Path(self.workspace.get())

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(value):
            naming, self.mapping = value
            for var, key in (
                (self.course_template, "course"),
                (self.section_template, "section"),
                (self.materials, "materials"),
                (self.quizzes, "quizzes"),
                (self.activity_template, "activity"),
            ):
                var.set(asdict(naming)[key])
            self.status.set("Impostazioni caricate.")

        self.start(lambda: load_settings(workspace), finish)

    # Salva le cartelle e i modelli di nomi attualmente impostati.
    def write_settings(self):
        if not self.account:
            self.status.set("Accedi prima di associare il workspace.")
            return
        workspace, naming, mapping, account = (
            Path(self.workspace.get()),
            self.naming(),
            dict(self.mapping),
            self.account,
        )
        limits = self.limits

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            save_settings(workspace, account, naming, mapping)
            if not self.demo:
                save_preferences(workspace, naming, limits)

        self.start(
            work,
            lambda _: self.status.set("Impostazioni salvate."),
        )

    # Calcola le destinazioni e le mostra prima di scaricare i file.
    def preview_plan(self):
        selected = self.selected()
        if not self.account or not selected:
            self.status.set("Accedi e seleziona almeno una risorsa.")
            return
        workspace, account, naming, mapping = (
            Path(self.workspace.get()),
            self.account,
            self.naming(),
            dict(self.mapping),
        )
        revision = self.plan_revision

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(tasks):
            if revision != self.plan_revision:
                self.status.set("Selezione o impostazioni cambiate: rigenera l'anteprima.")
                return
            self.tasks = tasks
            self.planned_workspace = workspace
            self.preview.configure(state="normal")
            self.preview.delete("1.0", "end")
            self.preview.insert(
                "end", "\n\n".join(f"{t.resource.name}\n  → {t.relative}" for t in tasks)
            )
            self.preview.configure(state="disabled")
            self.status.set(f"Piano pronto: {len(tasks)} risorse. Nessun file scaricato.")

        self.start(lambda: plan(selected, workspace, account, naming, mapping), finish)

    # Prepara il piano e avvia il download usando le opzioni selezionate.
    def download(self):
        if not self.db_session:
            self.status.set("Accedi o registra un utente DB prima di scaricare.")
            return
        if not self.account or not self.client:
            self.status.set(
                "Accedi prima di scaricare; il catalogo offline è consultabile senza login."
            )
            return
        resources = self.selected() if self.tree.selection() else list(self.catalog.resources)
        if not resources:
            self.status.set("Nessuna risorsa da scaricare. Scansiona la FAD.")
            return
        if any(not resource.url for resource in resources):
            self.status.set(
                "Premi «Scansiona FAD» per aggiornare i riferimenti dei materiali locali."
            )
            return
        client, account, workspace = (
            self.client,
            self.account,
            Path(self.workspace.get()),
        )
        naming, mapping = self.naming(), dict(self.mapping)
        from .extensions_gui import options

        transfer_options = options()

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            reauthenticate = None if self.demo or self.sso_session else self.reauthenticate
            downloader = Downloader(
                client, account, reauthenticate, self.archive, self.db_session, **transfer_options
            )
            tasks = plan(resources, workspace, account, naming, mapping)
            report = downloader.run(tasks, workspace, self.emit)
            if not self.demo:
                try:
                    save_preferences(workspace, naming, self.limits)
                except (FadError, OSError) as exc:
                    failure("settings.remember_failed", exc)
                    self.emit(
                        "Download concluso; impossibile ricordare la cartella per il prossimo avvio."
                    )
            return report

        self.start(work, self.downloaded)

    # Apre il pannello di archivio, SSO e aggiornamenti.
    def extensions(self):
        from .extensions_gui import show

        show(self)

    # Mostra l'esito del download e raccoglie le risorse che richiedono un nuovo tentativo.
    def downloaded(self, report):
        self.last_failed = set()
        for result in report["results"]:
            if result["status"] in {"fallito", "annullato", "conflitto", "archiviazione_fallita"}:
                self.last_failed.add(result["resource_id"])
            self.append(f"{result['status']}: {result['name']} {result['message']}")
        self.status.set(" | ".join(f"{k}: {v}" for k, v in report["counts"].items()))

    # Ripropone i download che richiedono un nuovo tentativo.
    def retry(self):
        nodes = [key for key in self.last_failed if self.tree.exists(key)]
        self.tree.selection_set(nodes)
        self.preview_plan()

    # Controlla che i file locali corrispondano alle impronte registrate.
    def verify_files(self):
        if not self.account:
            self.status.set("Accedi alla FAD prima di confrontare i file locali.")
            return
        workspace = Path(self.workspace.get())
        account = self.account

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            from .services import compare_catalog

            catalog = demo_catalog() if self.demo else self.moodle.scan(self.emit, self.emit)
            changes = save_catalog(workspace, account, catalog)
            result = compare_catalog(catalog, workspace, account)
            result["changed"] = changes.get("changed", [])
            return catalog, changes, result

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(value):
            catalog, changes, result = value
            self.scanned((catalog, changes))
            self.status.set(
                f"Verificati {result['checked']} file; problemi: {len(result['issues'])}. "
                f"Risorse mancanti: {len(result['missing'])}; aggiornate sulla FAD: {len(result['changed'])}."
            )
            for name in result["missing"]:
                self.append("Da scaricare: " + name)
            for issue in result["issues"]:
                self.append(issue)
            for warning in catalog.warnings:
                self.append("Verifica parziale: " + warning)

        self.start(work, finish)

    # Apre nel browser l'indice locale della raccolta.
    def open_index(self):
        path = Path(self.workspace.get()) / ".fad" / "index.html"
        if path.is_file() and not path.is_symlink():
            webbrowser.open(path.resolve().as_uri())
        else:
            self.status.set("Indice non presente: completa almeno un download.")

    # Segnala la necessità di ripetere il login durante un download.
    def reauthenticate(self):
        """Eseguito nel worker: nessun accesso ai widget."""
        from .env_config import read_credentials

        username, password = read_credentials(self.env_file)
        if username != self.login_username:
            password = None
        if not password:
            raise FadError("AUTH_REQUIRED", "Nuovo accesso manuale necessario; piano conservato.")
        try:
            return self.moodle.login(self.login_username, password)
        finally:
            password = None

    # Carica un catalogo locale salvato in precedenza.
    def open_catalog(self):
        workspace, account = Path(self.workspace.get()), self.account
        self.start(lambda: load_catalog(workspace, account), self.scanned)

    # Mostra il report dell'ultima esecuzione disponibile.
    def read_report(self):
        from .storage import SafeRoot

        workspace = Path(self.workspace.get())

        # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
        def work():
            report = SafeRoot(workspace).json(".fad/report.json")
            if report is None:
                raise FadError("STATE", "Report locale non presente.")
            return report

        self.start(work, self.downloaded)

    # Visualizza le operazioni previste dal piano corrente.
    def show_tasks(self, tasks, workspace):
        self.tasks, self.planned_workspace = tasks, workspace
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert(
            "end", "\n\n".join(f"{t.resource.name}\n  → {t.relative}" for t in tasks)
        )
        self.preview.configure(state="disabled")
        self.status.set(
            f"Anteprima recuperata: {len(tasks)} risorse. Controlla le destinazioni prima di scaricare."
        )

    # Recupera le operazioni rimaste in sospeso nella raccolta.
    def resume_plan(self):
        if not self.account:
            self.status.set("Accedi allo stesso account prima di recuperare il piano.")
            return
        workspace, account = Path(self.workspace.get()), self.account
        self.start(
            lambda: load_pending(workspace, account),
            lambda tasks: self.show_tasks(tasks, workspace),
        )

    # Prepara destinazioni alternative per conservare i file modificati dall'utente.
    def copy_conflicts(self):
        if not self.account:
            self.status.set("Accedi prima di scaricare copie alternative.")
            return
        from .services import alternate_tasks

        workspace, account = Path(self.workspace.get()), self.account
        self.start(
            lambda: alternate_tasks(workspace, account),
            lambda tasks: self.show_tasks(tasks, workspace),
        )

    # Copia i file di stato della raccolta nella destinazione scelta.
    def backup(self):
        workspace = Path(self.workspace.get())
        self.start(
            lambda: backup_state(workspace),
            lambda path: self.status.set("Backup dello stato creato: " + path),
        )

    # Ripristina lo stato da un backup scelto dall'utente.
    def restore(self):
        workspace = Path(self.workspace.get())

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(inventory):
            self.append("Temporanei rilevati: " + str(len(inventory["temporary_files"])))
            if not inventory["backups"]:
                self.status.set("Nessun backup disponibile.")
                return
            folder = simpledialog.askstring(
                "Ripristina stato",
                "Backup disponibili:\n" + "\n".join(inventory["backups"]),
                initialvalue=inventory["backups"][-1],
            )
            if folder and messagebox.askyesno(
                "Ripristina stato",
                "Ripristinare il backup? Lo stato attuale verrà conservato. I materiali non saranno modificati.",
            ):
                self.start(
                    lambda: restore_state(workspace, folder),
                    lambda _: self.status.set("Stato ripristinato. Riapri catalogo e report."),
                )

        self.start(lambda: recovery_inventory(workspace), finish)

    # Apre i campi per modificare i limiti di rete e di dimensione.
    def edit_limits(self):
        dialog = tk.Toplevel(self.window)
        dialog.title("Limiti operativi")
        fields = {}
        for row, (key, value) in enumerate(asdict(self.limits).items()):
            ttk.Label(dialog, text=key).grid(row=row, column=0, padx=10, pady=4)
            fields[key] = tk.StringVar(value=str(value))
            ttk.Entry(dialog, textvariable=fields[key]).grid(row=row, column=1, padx=10)
        message = tk.StringVar(
            value="Dimensioni in byte; tempi in secondi. Salva impostazioni per conservarli."
        )
        ttk.Label(dialog, textvariable=message).grid(row=len(fields), columnspan=2, padx=10, pady=8)

        # Controlla e applica i nuovi limiti inseriti nella finestra.
        def apply():
            try:
                self.limits = Limits(**{key: int(var.get()) for key, var in fields.items()})
            except (ValueError, FadError):
                message.set("Valori non validi o oltre il massimo consentito.")
                return
            if self.client and hasattr(self.client, "limits"):
                self.client.limits = self.limits
            dialog.destroy()

        ttk.Button(dialog, text="Applica", command=apply).grid(
            row=len(fields) + 1, columnspan=2, pady=8
        )

    # Invia al thread di lavoro la richiesta di annullamento.
    def cancel_work(self):
        event("gui.cancel_requested")
        self.cancel.set()

    # Apre il file dei log disponibile per la sessione corrente.
    def open_log(self):
        from . import observability

        if observability.log_path:
            webbrowser.open(observability.log_path.as_uri())
        else:
            self.status.set("Log su file disabilitati.")

    # Mostra il modulo di accesso o registrazione e lo chiude solo dopo il successo.
    def db_login(self, register=False):
        if self.future:
            self.status.set("Attendi il completamento dell'operazione corrente.")
            return
        if self.db_login_dialog and self.db_login_dialog.winfo_exists():
            if self.db_login_register == register:
                self.db_login_dialog.lift()
                return
            self.db_login_dialog.destroy()
        dialog = tk.Toplevel(self.window)
        self.db_login_dialog, self.db_login_register = dialog, register
        dialog.title("Registrazione DB" if register else "Accesso DB")
        dialog.transient(self.window)
        dialog.resizable(False, False)
        body = ttk.Frame(dialog, padding=20)
        body.pack(fill="both", expand=True)
        username = tk.StringVar(
            value=self.db_session.username if self.db_session and not register else ""
        )
        password, confirmation = tk.StringVar(), tk.StringVar()
        message = tk.StringVar()
        ttk.Label(body, text="Nome utente DB").pack(anchor="w")
        user_entry = ttk.Entry(body, textvariable=username, width=42)
        user_entry.pack(fill="x", pady=(4, 12))
        ttk.Label(body, text="Password DB").pack(anchor="w")
        password_entry = ttk.Entry(body, textvariable=password, show="?", width=42)
        password_entry.pack(fill="x", pady=(4, 12))
        entries = [user_entry, password_entry]
        if register:
            ttk.Label(body, text="Ripeti password (almeno 8 caratteri)").pack(anchor="w")
            repeat = ttk.Entry(body, textvariable=confirmation, show="?", width=42)
            repeat.pack(fill="x", pady=(4, 12))
            entries.append(repeat)
        ttk.Label(body, textvariable=message, wraplength=380, justify="left").pack(
            anchor="w", pady=8
        )
        busy = [False]

        # Richiede la chiusura dopo aver annullato l'eventuale lavoro in corso.
        def close():
            if busy[0]:
                return
            password.set("")
            confirmation.set("")
            self.db_login_dialog = None
            dialog.destroy()

        # Legge il modulo DB e avvia l'accesso o la registrazione.
        def submit():
            if busy[0] or self.future:
                return
            name, secret = username.get().strip(), password.get()
            if not name or not secret:
                message.set("Inserisci nome utente e password DB.")
                return
            if register and secret != confirmation.get():
                message.set("Le password non coincidono.")
                return
            previous = self.db_session
            busy[0] = True
            for entry in entries:
                entry.configure(state="disabled")
            submit_button.configure(state="disabled")
            message.set("Registrazione in corso?" if register else "Accesso DB in corso?")

            # Esegue la parte lenta nel thread di lavoro, restituendo i dati alla finestra.
            def work():
                try:
                    if register:
                        self.archive.register(name, secret)
                    session = self.archive.login(name, secret)
                    if previous:
                        self.archive.logout(previous)
                    return session, None
                except Exception as exc:
                    failure("db.access_failed", exc)
                    error = (
                        str(exc)
                        if isinstance(exc, FadError)
                        else "Accesso DB non completato: riprova o controlla il database."
                    )
                    return None, error

            # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
            def finish(value):
                session, error = value
                busy[0] = False
                for entry in entries:
                    entry.configure(state="normal")
                submit_button.configure(state="normal")
                if error:
                    message.set(error)
                    self.status.set(error)
                    self.append("Accesso DB non riuscito: " + error)
                    password_entry.focus_set()
                    return
                self.close_db_views()
                self.db_session = session
                self.update_account_buttons()
                self.db_label.set("Utente DB: " + session.username)
                base = Path.home() / ("FAD-demo" if self.demo else "FAD")
                self.workspace.set(str(base / "utenti" / str(session.user_id)))
                self.catalog, self.mapping = Catalog(), {}
                self.populate()
                self.status.set("Accesso DB riuscito. Scansiona FAD o apri il tuo archivio.")
                self.append("Accesso DB riuscito.")
                self.section_popups["Utenti database SQLite"].withdraw()
                close()
                self.local_view = False
                self.restore_downloaded_collection(search_other_collections=False)

            self.start(work, finish)

        submit_button = ttk.Button(
            body, text="Registrati" if register else "Accedi", command=submit
        )
        submit_button.pack(fill="x", pady=6)
        if not register:
            ttk.Button(body, text="Crea un account DB", command=lambda: self.db_login(True)).pack(
                fill="x", pady=4
            )
        ttk.Button(body, text="Annulla", command=close).pack(fill="x", pady=4)
        dialog.bind("<Return>", lambda _: submit())
        dialog.bind("<Escape>", lambda _: close())
        dialog.protocol("WM_DELETE_WINDOW", close)
        user_entry.focus_set()

    # Revoca la sessione DB e aggiorna i pulsanti di accesso.
    def db_logout(self):
        if not self.db_session:
            return
        session = self.db_session

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(_):
            self.close_db_views()
            self.db_session = None
            self.update_account_buttons()
            self.db_label.set("Utente DB: nessuno")
            self.invalidate()
            self.status.set("Utente DB disconnesso. Il login FAD resta separato.")

        self.start(lambda: self.archive.logout(session), finish)

    # Mostra lo storico dell'utente DB e permette di ripristinare i file.
    def db_history(self):
        if not self.db_session:
            self.status.set("Accedi come utente DB.")
            return
        session = self.db_session

        # Applica il risultato ai widget nel thread principale dopo la conclusione del lavoro.
        def finish(rows):
            dialog = tk.Toplevel(self.window)
            self.db_dialogs.append(dialog)
            dialog.title("Archivio BLOB - " + session.username)
            dialog.geometry("1000x500")
            tree = ttk.Treeview(dialog, columns=("course", "status", "files"), show="tree headings")
            tree.heading("#0", text="Risorsa scaricata")
            for key, title in (("course", "Corso"), ("status", "Esito"), ("files", "File BLOB")):
                tree.heading(key, text=title)
            tree.pack(fill="both", expand=True)
            for row in rows:
                tree.insert(
                    "",
                    "end",
                    iid=str(row["id"]),
                    text=row["name"],
                    values=(row["course"], row["status"], row["file_count"]),
                )

            # Ripristina lo stato da un backup scelto dall'utente.
            def restore():
                selected = tree.selection()
                if not selected:
                    return
                download_id = int(selected[0])

                # Legge il download selezionato nello storico dell'archivio.
                def choose(files):
                    if not files:
                        self.status.set("Nessun BLOB per questa operazione.")
                        return
                    picker = tk.Toplevel(dialog)
                    self.db_dialogs.append(picker)
                    picker.title("File BLOB della risorsa")
                    picker.geometry("800x350")
                    items = ttk.Treeview(picker, columns=("bytes",), show="tree headings")
                    items.heading("#0", text="File principale e allegati")
                    items.heading("bytes", text="Byte")
                    items.pack(fill="both", expand=True)
                    for index, item in enumerate(files):
                        items.insert(
                            "",
                            "end",
                            iid=str(index),
                            text=item["relative_path"],
                            values=(item["size"],),
                        )

                    # Legge il percorso di destinazione scelto per il report PDF.
                    def save():
                        choice = items.selection()
                        if not choice:
                            return
                        item = files[int(choice[0])]
                        destination = filedialog.asksaveasfilename(
                            parent=picker,
                            title="Ripristina BLOB (scegliere un nuovo file)",
                            initialfile=Path(item["relative_path"]).name,
                        )
                        if destination:
                            self.start(
                                lambda: self.archive.restore(
                                    session, item["object_id"], Path(destination)
                                ),
                                lambda _: self.status.set("Oggetto ripristinato dal BLOB."),
                            )

                    ttk.Button(picker, text="Ripristina file selezionato", command=save).pack(
                        pady=6
                    )

                self.start(lambda: self.archive.files(session, download_id), choose)

            ttk.Button(dialog, text="File BLOB e ripristino", command=restore).pack(pady=8)
            ttk.Label(
                dialog, text="I file restano nel database anche se cancellati dal workspace."
            ).pack()

        self.start(lambda: self.archive.history(session), finish)

    # Importa nel database i materiali della raccolta selezionata.
    def db_import(self):
        if not self.db_session:
            self.status.set("Accedi come utente DB prima di importare.")
            return
        session, workspace = self.db_session, Path(self.workspace.get())
        self.start(
            lambda: self.archive.import_workspace(session, workspace),
            lambda r: self.status.set(f"BLOB importati: {r['imported']}; problemi: {r['failed']}."),
        )

    # Esporta un report PDF dei download dell'utente autenticato.
    def db_pdf(self):
        if not self.db_session:
            self.status.set("Accedi come utente DB per creare il tuo report.")
            return
        destination = filedialog.asksaveasfilename(
            title="Report personale download",
            defaultextension=".pdf",
            initialfile="report_download.pdf",
            filetypes=[("PDF", "*.pdf")],
        )
        if destination:
            from .pdf_reports import export_user_report

            session = self.db_session
            self.start(
                lambda: export_user_report(self.archive, session, Path(destination)),
                lambda path: self.status.set("Report PDF salvato: " + str(path)),
            )

    # Chiude le finestre che mostrano i dati della sessione DB corrente.
    def close_db_views(self):
        for dialog in self.db_dialogs:
            if dialog.winfo_exists():
                dialog.destroy()
        self.db_dialogs.clear()

    # Richiede la chiusura dopo aver annullato l'eventuale lavoro in corso.
    def close(self):
        if self.future and not messagebox.askyesno(
            "Operazione in corso", "Annullare e chiudere al termine della richiesta corrente?"
        ):
            return
        self.closing = True
        event("gui.close_requested")
        self.cancel.set()
        self.status.set("Chiusura in corso…")


# Crea la finestra principale e avvia il ciclo degli eventi Tkinter.
def launch(demo=False, env_file=None, database=None):
    try:
        window = tk.Tk()
    except tk.TclError:
        print("Display grafico non disponibile. Usa --help per i comandi da terminale.")
        return 1
    try:
        App(window, demo, env_file, database)
    except FadError as exc:
        messagebox.showerror("Avvio non riuscito", str(exc))
        window.destroy()
        return 2
    except OSError:
        messagebox.showerror(
            "Avvio non riuscito",
            "Impossibile aprire il database: controllare percorso, permessi e spazio.",
        )
        window.destroy()
        return 2
    window.mainloop()
    return 0
