# Importa le librerie e i componenti necessari al modulo.
import json
import os
import subprocess
import sys
import time

import pytest

from fad_downloader.cli import main


# Prova storico e ripristino dal terminale usando i soli file locali.
def test_cli_download_history_and_restore_are_offline(tmp_path, capsys):
    workspace = str(tmp_path / "workspace")
    args = ["--no-log"]
    assert main(args + ["download", "--demo", "--workspace", workspace, "--workers", "2"]) == 0
    report = json.loads(capsys.readouterr().out)
    resource = report["results"][0]["resource_id"]
    command = ["--workspace", workspace, "--resource-id", resource]
    assert main(args + ["versions"] + command) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1
    assert main(args + ["version-restore"] + command + ["--number", "1"]) == 0
    restored = json.loads(capsys.readouterr().out)
    assert all((tmp_path / "workspace" / path).is_file() for path in restored["paths"])


# Verifica che i comandi aggiuntivi possano funzionare senza Tkinter.
def test_cli_extensions_do_not_import_tk():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from fad_downloader.cli import parser; import sys; p=parser(); "
            "p.parse_args(['sso-login']); "
            "assert 'tkinter' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        env=dict(os.environ),
    )
    assert result.returncode == 0, result.stderr


# Controlla che i comandi rimossi non siano più accettati dal terminale.
@pytest.mark.parametrize(
    "command",
    [
        "api-info",
        "api-call",
        "upload",
        "schedule-add",
        "schedule-list",
        "schedule-cancel",
        "schedule-run",
    ],
)
def test_removed_cli_commands_are_unavailable(command):
    from fad_downloader.cli import parser

    with pytest.raises(SystemExit) as error:
        parser().parse_args([command])
    assert error.value.code == 2


# Prova il pannello delle estensioni e il download demo dalla GUI.
@pytest.mark.gui
def test_extensions_panel_and_demo_download(tmp_path):
    import tkinter as tk
    from tkinter import ttk
    from fad_downloader.gui import App

    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("Display non disponibile")
    app = App(window, demo=True)
    app.workspace.set(str(tmp_path))
    try:
        app.extensions()
        window.update()
        dialog = next(
            w
            for w in window.winfo_children()
            if isinstance(w, tk.Toplevel)
            and w.title() == "Trasferimenti, automazioni e integrazioni"
        )
        notebook = next(w for w in dialog.winfo_children() if isinstance(w, ttk.Notebook))
        assert {notebook.tab(tab, "text") for tab in notebook.tabs()} == {
            "Download",
            "Versioni",
            "Moodle / SSO",
            "Aggiornamenti",
        }
        for tab in notebook.tabs():
            notebook.select(tab)
            window.update()
            frame = window.nametowidget(tab)
            assert frame.winfo_width() > 500
        app.tree.selection_set(())
        app.download()
        deadline = time.monotonic() + 15
        while app.future and time.monotonic() < deadline:
            window.update()
            time.sleep(0.01)
        assert app.future is None
        assert (tmp_path / ".fad/versions").is_dir()
        assert (tmp_path / ".fad/report.json").is_file()
    finally:
        app.cancel.set()
        app.pool.shutdown(wait=True)
        if app.db_session:
            app.archive.logout(app.db_session)
        window.destroy()
