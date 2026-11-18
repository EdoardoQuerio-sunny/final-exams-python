# Importa le librerie e i componenti necessari al modulo.
import time

import pytest


# Verifica che all'avvio compaiano i materiali già scaricati usando i dati locali.
@pytest.mark.gui
@pytest.mark.parametrize("stored_in", ["workspace", "database", "empty"])
def test_startup_restores_downloaded_materials_without_login_or_scan(
    tmp_path, monkeypatch, stored_in
):
    import tkinter as tk
    from dataclasses import replace
    from unittest.mock import Mock

    from fad_downloader import gui
    from fad_downloader.database import Archive
    from fad_downloader.demo import DEMO_ACCOUNT, DemoHttp, catalog
    from fad_downloader.domain import Limits, Naming, identifier
    from fad_downloader.services import Downloader, plan
    from fad_downloader.state import (
        find_downloaded_collection,
        preferences,
        save_catalog,
        save_preferences,
    )

    workspace = tmp_path / "saved"
    database = tmp_path / "users.sqlite3"
    expected = set()
    if stored_in != "empty":
        found = catalog()
        previous = replace(found.resources[0], id=identifier("previous"), name="precedente.py")
        target = workspace if stored_in == "workspace" else tmp_path / "original"
        save_catalog(target, DEMO_ACCOUNT, found)
        tasks = plan([found.resources[0], previous], target, DEMO_ACCOUNT, Naming())
        archive, session = None, None
        if stored_in == "database":
            archive = Archive(database)
            archive.register("alice", "AlicePassword!")
            session = archive.login("alice", "AlicePassword!")
            save_catalog(workspace, DEMO_ACCOUNT, found)
        Downloader(DemoHttp(), DEMO_ACCOUNT, archive=archive, user_session=session).run(
            tasks, target
        )
        if archive:
            archive.logout(session)
        expected = {task.resource.id for task in tasks}
    save_preferences(workspace, Naming(), Limits())
    monkeypatch.setattr(
        gui,
        "find_downloaded_collection",
        lambda selected, fallback: find_downloaded_collection(selected, tmp_path / "FAD"),
    )
    moodle = Mock(side_effect=AssertionError("Il caricamento locale non richiede Moodle"))
    monkeypatch.setattr(gui, "Moodle", moodle)
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("Display non disponibile")
    window.withdraw()
    app = gui.App(window, env_file=tmp_path / ".env", database=database)
    app.scan = Mock()
    try:
        window.update()
        deadline = time.monotonic() + 10
        while app.future and time.monotonic() < deadline:
            window.update()
            time.sleep(0.01)
        assert app.future is None
        assert set(app.nodes) == expected
        assert app.account is None and app.db_session is None
        app.scan.assert_not_called()
        moodle.assert_not_called()
        if stored_in != "empty":
            assert app.local_view
            assert "2 materiali già scaricati" in app.status.get()
            marker = "scaricato" if stored_in == "workspace" else "archiviato nel DB"
            assert all(marker in app.tree.item(key, "values")[0] for key in expected)
            if stored_in == "database":
                assert app.nodes[found.resources[0].id].section == found.resources[0].section
            if stored_in == "workspace":
                app.archive.register("alice", "AlicePassword!")
                app.db_session = app.archive.login("alice", "AlicePassword!")
                app.account, app.client = DEMO_ACCOUNT, DemoHttp(app.cancel)
                next_workspace = tmp_path / "next"
                app.workspace.set(str(next_workspace))
                app.tree.selection_set(found.resources[0].id)
                app.download()
                deadline = time.monotonic() + 10
                while app.future and time.monotonic() < deadline:
                    window.update()
                    time.sleep(0.01)
                assert app.future is None
                assert preferences()["workspace"] == str(next_workspace)
        else:
            assert not workspace.exists()
    finally:
        app.cancel.set()
        app.pool.shutdown(wait=True)
        if app.db_session:
            app.archive.logout(app.db_session)
        if app.client:
            app.client.close()
        window.destroy()


# Prova dalla GUI demo anteprima, download e verifica dei file.
@pytest.mark.gui
def test_gui_demo_preview_download_verify(tmp_path, monkeypatch):
    import tkinter as tk
    from fad_downloader.gui import App

    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("Display non disponibile")
    window.withdraw()
    app = App(window, demo=True)
    app.workspace.set(str(tmp_path))

    # Elabora gli eventi Tkinter in attesa della conclusione del lavoro in background.
    def drain():
        deadline = time.monotonic() + 10
        while app.future and time.monotonic() < deadline:
            window.update()
            time.sleep(0.01)
        assert app.future is None

    try:
        app.select_all()
        window.update()
        app.preview_plan()
        drain()
        assert len(app.tasks) == 3
        app.tree.selection_set(())
        window.update()
        assert not app.tasks
        app.download()
        drain()
        assert (tmp_path / ".fad/index.html").is_file()
        assert len(app.archive.history(app.db_session)) == 3
        monkeypatch.setattr(
            "fad_downloader.gui.filedialog.asksaveasfilename",
            lambda **kw: str(tmp_path / "user-report.pdf"),
        )
        app.db_pdf()
        drain()
        assert (tmp_path / "user-report.pdf").read_bytes().startswith(b"%PDF")

        # Prova entrambe le finestre dell'archivio e il ripristino con gli allegati.
        from tkinter import ttk

        app.db_history()
        drain()
        history = app.db_dialogs[-1]
        history_tree = next(w for w in history.winfo_children() if isinstance(w, ttk.Treeview))
        assert len(history_tree.get_children()) == 3
        history_tree.selection_set(history_tree.get_children()[0])
        next(w for w in history.winfo_children() if isinstance(w, ttk.Button)).invoke()
        drain()
        picker = app.db_dialogs[-1]
        files_tree = next(w for w in picker.winfo_children() if isinstance(w, ttk.Treeview))
        files = app.archive.files(app.db_session, int(history_tree.selection()[0]))
        for index, item in enumerate(files):
            destination = tmp_path / f"restored-{index}.bin"
            monkeypatch.setattr(
                "fad_downloader.gui.filedialog.asksaveasfilename",
                lambda destination=destination, **kw: str(destination),
            )
            files_tree.selection_set(str(index))
            next(w for w in picker.winfo_children() if isinstance(w, ttk.Button)).invoke()
            drain()
            assert destination.read_bytes() == (tmp_path / item["relative_path"]).read_bytes()
            assert "ripristinato" in app.status.get()
        app.close_db_views()
        app.verify_files()
        drain()
        assert "problemi: 0" in app.status.get()
        assert "Risorse mancanti: 0" in app.status.get()
        from fad_downloader.services import compare_catalog
        from fad_downloader.storage import SafeRoot, load_manifest

        record = next(iter(load_manifest(SafeRoot(tmp_path), app.account)["records"].values()))
        (tmp_path / record["path"]).unlink()
        comparison = compare_catalog(app.catalog, tmp_path, app.account)
        assert len(comparison["missing"]) == 1
        assert len(comparison["issues"]) == 1
        app.scan()
        drain()
        assert not app.changes["new"]  # Verification already saved the fresh FAD scan.
        app.catalog.resources = []
        app.open_catalog()
        drain()
        assert len(app.catalog.resources) == 3
        app.read_report()
        drain()
        app.backup()
        drain()
        assert "Backup" in app.status.get()
        from fad_downloader.domain import Section

        app.catalog.sections = [Section("1", 1, "Uguale", 1), Section("2", 1, "Uguale", 2)]
        app.populate()
        assert app.tree.exists("course:1:section:1")
        assert app.tree.exists("course:1:section:2")
        app.tree.selection_set("course:1:section:2")
        assert not app.selected()
    finally:
        app.cancel.set()
        app.pool.shutdown(wait=True)
        window.destroy()
