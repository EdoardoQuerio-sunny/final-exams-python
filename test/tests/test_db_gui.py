# Importa le librerie e i componenti necessari al modulo.
import time

import pytest


# Prova dalla GUI registrazione, cambio utente e uscita dal database.
@pytest.mark.gui
def test_register_switch_and_logout_database_users(tmp_path, monkeypatch):
    import tkinter as tk
    from pathlib import Path
    from tkinter import ttk
    from fad_downloader.gui import App

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))

    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("Display non disponibile")
    window.withdraw()
    app = App(window, env_file=tmp_path / ".env", database=tmp_path / "archive.sqlite3")

    # Elabora gli eventi Tkinter in attesa della conclusione del lavoro in background.
    def drain():
        deadline = time.monotonic() + 10
        while app.future and time.monotonic() < deadline:
            window.update()
            time.sleep(0.01)
        assert app.future is None

    # Compila il modulo DB simulando l'inserimento dell'utente.
    def form():
        dialog = app.db_login_dialog
        body = next(w for w in dialog.winfo_children() if isinstance(w, ttk.Frame))
        entries = [w for w in body.winfo_children() if isinstance(w, ttk.Entry)]
        submit = next(
            w
            for w in body.winfo_children()
            if isinstance(w, ttk.Button) and w.cget("text") in {"Accedi", "Registrati"}
        )
        return dialog, body, entries, submit

    try:
        for name, pw in (("alice", "AlicePassword!"), ("bob", "BobPassword!")):
            previous = app.db_session
            app.db_login(register=True)
            dialog, _, entries, submit = form()
            for entry, value in zip(entries, [name, pw, pw]):
                entry.insert(0, value)
            submit.invoke()
            drain()
            assert app.db_login_dialog is None
            assert app.db_session.username == name
            assert app.db_login_button.cget("text") == "DB: " + name
            assert app.section_buttons["Utenti database SQLite"].cget("text") == "DB: " + name
            if previous:
                from fad_downloader.domain import FadError

                with pytest.raises(FadError):
                    app.archive.history(previous)
        app.db_logout()
        drain()
        assert app.db_session is None
        assert app.db_login_button.cget("text") == "Accedi DB"
        assert (
            app.section_buttons["Utenti database SQLite"].cget("text") == "Utenti database SQLite"
        )

        # Un accesso rifiutato mantiene visibili modulo ed errore, permettendo il retry.
        app.db_login()
        dialog, body, entries, submit = form()
        entries[0].insert(0, "bob")
        entries[1].insert(0, "WrongPassword!")
        submit.invoke()
        drain()
        assert app.db_session is None
        assert dialog.winfo_exists()
        assert app.db_login_dialog is dialog
        messages = [w.cget("text") for w in body.winfo_children() if isinstance(w, ttk.Label)]
        assert any("Credenziali utente DB non valide" in text for text in messages)
        entries[1].delete(0, "end")
        entries[1].insert(0, "BobPassword!")
        submit.invoke()
        drain()
        assert app.db_login_dialog is None
        assert app.db_session.username == "bob"
        assert app.db_login_button.cget("text") == "DB: bob"
        app.db_logout()
        drain()
    finally:
        app.pool.shutdown(wait=True)
        window.destroy()
