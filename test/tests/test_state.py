# Importa le librerie e i componenti necessari al modulo.
from dataclasses import replace

import pytest

from fad_downloader.demo import DEMO_ACCOUNT, DemoHttp, catalog
from fad_downloader.domain import Account, Catalog, FadError, Limits, Naming, identifier
from fad_downloader.services import Downloader, alternate_tasks, plan, verify
from fad_downloader.state import (
    backup_state,
    find_downloaded_collection,
    load_downloaded_catalog,
    load_catalog,
    load_pending,
    preferences,
    recovery_inventory,
    restore_state,
    save_catalog,
    save_pending,
    save_preferences,
)
from fad_downloader.storage import SafeRoot


# Prepara una raccolta locale con catalogo e materiali demo già scaricati.
def downloaded_collection(workspace):
    found = catalog()
    historic = replace(found.resources[0], id=identifier("historic"), name="precedente.py")
    save_catalog(workspace, DEMO_ACCOUNT, found)
    tasks = plan([found.resources[0], historic], workspace, DEMO_ACCOUNT, Naming())
    Downloader(DemoHttp(), DEMO_ACCOUNT).run(tasks, workspace)
    return {task.resource.id for task in tasks}


# Verifica l'elenco locale dei download storici ed esclude le risorse mai scaricate.
def test_local_downloads_include_historic_records_and_exclude_unselected_resources(tmp_path):
    expected = downloaded_collection(tmp_path)
    saved_manifest = (tmp_path / ".fad/manifest.json").read_bytes()
    loaded, changes = load_downloaded_catalog(tmp_path)
    assert {r.id for r in loaded.resources} == expected
    assert set(changes["downloaded"]) == expected
    assert changes["missing"] == []
    assert (tmp_path / ".fad/manifest.json").read_bytes() == saved_manifest


# Controlla che i materiali scaricati siano elencati anche con catalogo assente o danneggiato.
@pytest.mark.parametrize("catalog_state", ["missing", "corrupt"])
def test_local_downloads_survive_missing_or_corrupt_catalog(tmp_path, catalog_state):
    expected = downloaded_collection(tmp_path)
    path = tmp_path / ".fad/catalog.json"
    if catalog_state == "missing":
        path.unlink()
    else:
        path.write_text('{"broken":true}')
    loaded, _ = load_downloaded_catalog(tmp_path)
    assert {r.id for r in loaded.resources} == expected
    assert all(not r.url for r in loaded.resources)


# Verifica il controllo dell'account e la segnalazione dei file locali mancanti.
def test_local_downloads_reject_mismatched_catalog_and_mark_missing_file(tmp_path):
    downloaded_collection(tmp_path)
    root = SafeRoot(tmp_path)
    manifest = root.json(".fad/manifest.json")
    key, record = next(iter(manifest["records"].items()))
    root.remove(record["path"])
    loaded, changes = load_downloaded_catalog(tmp_path)
    assert len(loaded.resources) == 2 and changes["missing"] == [key]
    saved = root.json(".fad/catalog.json")
    saved["account"] = Account(DEMO_ACCOUNT.origin, "different").key
    root.write_json(".fad/catalog.json", saved)
    with pytest.raises(FadError, match="account diversi"):
        load_downloaded_catalog(tmp_path)


# Controlla la scelta della raccolta recente e il salto dei file di stato danneggiati.
def test_find_local_downloads_uses_recent_user_workspace_and_skips_corrupt_state(tmp_path):
    import os

    previous = tmp_path / "previous"
    home = tmp_path / "FAD"
    recent = home / "utenti/1"
    downloaded_collection(previous)
    downloaded_collection(recent)
    corrupt = SafeRoot(home / "utenti/2", create=True)
    corrupt.write_json(".fad/manifest.json", {"version": 99})
    for number, folder in enumerate((previous, recent, corrupt.root), 1):
        os.utime(folder / ".fad/manifest.json", (number, number))
    selected, loaded, _ = find_downloaded_collection(previous, home)
    assert selected == recent
    assert len(loaded.resources) == 2
    assert find_downloaded_collection(tmp_path / "absent", tmp_path / "empty") is None
    assert not (tmp_path / "empty").exists()


# Verifica il confronto tra cataloghi e l'isolamento degli account.
def test_catalog_changes_and_account_isolation(tmp_path):
    found = catalog()
    changes = save_catalog(tmp_path, DEMO_ACCOUNT, found)
    assert len(changes["new"]) == 3
    loaded, _ = load_catalog(tmp_path, DEMO_ACCOUNT)
    assert loaded.resources == found.resources
    changed = Catalog(found.courses, [replace(found.resources[0], name="rinominato")])
    changes = save_catalog(tmp_path, DEMO_ACCOUNT, changed)
    assert changes["changed"] == [found.resources[0].id]
    assert len(changes["not_seen"]) == 2
    with pytest.raises(FadError, match="altro account"):
        load_catalog(tmp_path, Account(DEMO_ACCOUNT.origin, "other"))


# Controlla lo stato dei file non più visibili quando la scansione è incompleta.
def test_removed_remote_preserves_materials_and_marks_unknown_if_partial(tmp_path):
    found = catalog()
    tasks = plan(found.resources, tmp_path, DEMO_ACCOUNT, Naming())
    Downloader(DemoHttp(), DEMO_ACCOUNT).run(tasks, tmp_path)
    save_catalog(tmp_path, DEMO_ACCOUNT, found)
    save_catalog(tmp_path, DEMO_ACCOUNT, Catalog(warnings=["parziale"]))
    root = SafeRoot(tmp_path)
    assert all(
        r["remote_state"] == "non_verificato"
        for r in root.json(".fad/manifest.json")["records"].values()
    )
    save_catalog(tmp_path, DEMO_ACCOUNT, Catalog())
    assert all(
        r["remote_state"] == "non_più_visibile"
        for r in root.json(".fad/manifest.json")["records"].values()
    )
    assert not verify(tmp_path)["issues"]


# Verifica che il catalogo salvato escluda i parametri segreti degli indirizzi.
def test_catalog_strips_secret_query(tmp_path):
    found = catalog()
    resource = replace(
        found.resources[0], url=found.resources[0].url + "?token=SECRET&forcedownload=1"
    )
    save_catalog(tmp_path, DEMO_ACCOUNT, Catalog(found.courses, [resource]))
    assert "SECRET" not in (tmp_path / ".fad/catalog.json").read_text()


# Prova il recupero del piano e il rifiuto di un account diverso.
def test_pending_recovered_and_wrong_account_rejected(tmp_path):
    tasks = plan(catalog().resources, tmp_path, DEMO_ACCOUNT, Naming())
    save_pending(tmp_path, DEMO_ACCOUNT, tasks)
    assert load_pending(tmp_path, DEMO_ACCOUNT) == tasks
    with pytest.raises(FadError):
        load_pending(tmp_path, Account(DEMO_ACCOUNT.origin, "other"))


# Controlla backup, ripristino e inventario dei file da recuperare.
def test_backup_restore_and_inventory(tmp_path):
    save_catalog(tmp_path, DEMO_ACCOUNT, catalog())
    folder = backup_state(tmp_path)
    save_catalog(tmp_path, DEMO_ACCOUNT, Catalog())
    restore_state(tmp_path, folder)
    assert len(load_catalog(tmp_path)[0].resources) == 3
    inventory = recovery_inventory(tmp_path)
    assert folder in inventory["backups"]
    with pytest.raises(FadError):
        restore_state(tmp_path, "../outside")


# Verifica il salvataggio delle preferenze e la validazione dei limiti.
def test_global_preferences_and_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    save_preferences(tmp_path / "workspace", Naming(), Limits(file_bytes=123))
    assert preferences()["limits"]["file_bytes"] == 123
    with pytest.raises(FadError):
        Limits(file_bytes=-1)
    with pytest.raises(FadError):
        Limits(timeout=1000)


# Controlla sottocartelle e segnaposto aggiuntivi nei percorsi di destinazione.
def test_subfolder_and_extended_naming(tmp_path):
    resource = replace(
        catalog().resources[0],
        subfolder="Pratica/Esercizi",
        section_index=2,
        activity_name="Allegati",
    )
    task = plan(
        [resource], tmp_path, DEMO_ACCOUNT, Naming(section="{section_index}_{section_name}")
    )[0]
    assert "/2_Introduzione/Materiali/1_Allegati/Pratica/Esercizi/" in task.relative
    with pytest.raises(FadError):
        plan([replace(resource, subfolder="../escape")], tmp_path, DEMO_ACCOUNT, Naming())


# Verifica che una destinazione alternativa conservi il file modificato.
def test_alternative_copy_preserves_modified_file(tmp_path):
    tasks = plan(catalog().resources[:1], tmp_path, DEMO_ACCOUNT, Naming())
    downloader = Downloader(DemoHttp(), DEMO_ACCOUNT)
    downloader.run(tasks, tmp_path)
    local = tmp_path / tasks[0].relative
    local.write_bytes(b"mio lavoro")
    assert downloader.run(tasks, tmp_path)["counts"] == {"conflitto": 1}
    copies = alternate_tasks(tmp_path, DEMO_ACCOUNT)
    assert copies[0].relative != tasks[0].relative
    assert downloader.run(copies, tmp_path)["counts"] == {"scaricato": 1}
    assert local.read_bytes() == b"mio lavoro"


# Controlla un solo nuovo tentativo di accesso e la corrispondenza dell'account.
def test_one_reauthentication_and_same_account_required(tmp_path):
    # Simula il componente necessario alla prova con dati controllati.
    class Expired(DemoHttp):
        # Prepara i dati della risposta o del client simulato usato nella prova.
        def __init__(self):
            super().__init__()
            self.expired = True

        # Simula la risposta HTTP necessaria alla verifica.
        def request(self, *args, **kwargs):
            if self.expired:
                raise FadError("AUTH_REQUIRED", "scaduta")
            return super().request(*args, **kwargs)

    client = Expired()
    calls = []

    # Simula il nuovo accesso e restituisce l'account previsto dalla prova.
    def login():
        calls.append(True)
        client.expired = False
        return DEMO_ACCOUNT

    tasks = plan(catalog().resources[:1], tmp_path, DEMO_ACCOUNT, Naming())
    result = Downloader(client, DEMO_ACCOUNT, login).run(tasks, tmp_path)
    assert result["counts"] == {"scaricato": 1}
    assert len(calls) == 1
    other = tmp_path / "other"
    tasks = plan(catalog().resources[:1], other, DEMO_ACCOUNT, Naming())
    result = Downloader(Expired(), DEMO_ACCOUNT, lambda: Account(DEMO_ACCOUNT.origin, "other")).run(
        tasks, other
    )
    assert result["counts"] == {"fallito": 1}
    assert len(load_pending(other, DEMO_ACCOUNT)) == 1


# Verifica il recupero del manifest conservando una copia dello stato danneggiato.
def test_restore_corrupt_manifest_and_preserve_raw_evidence(tmp_path):
    save_catalog(tmp_path, DEMO_ACCOUNT, catalog())
    folder = backup_state(tmp_path)
    (tmp_path / ".fad/manifest.json").write_bytes(b"{corrupt")
    assert folder in recovery_inventory(tmp_path)["backups"]
    restore_state(tmp_path, folder)
    assert len(load_catalog(tmp_path)[0].resources) == 3
    backups = recovery_inventory(tmp_path)["backups"]
    assert any((tmp_path / path / "manifest.json").read_bytes() == b"{corrupt" for path in backups)


# Controlla che uno schema più recente non venga sovrascritto automaticamente.
def test_future_schema_is_not_automatically_replaced(tmp_path):
    save_catalog(tmp_path, DEMO_ACCOUNT, catalog())
    folder = backup_state(tmp_path)
    SafeRoot(tmp_path).write_json(
        ".fad/manifest.json", {"version": 99, "account": DEMO_ACCOUNT.key, "records": {}}
    )
    with pytest.raises(FadError, match="futuro"):
        restore_state(tmp_path, folder)


# Verifica che il recupero riconosca soltanto i temporanei creati dall'applicazione.
def test_recovery_identifies_only_application_temporaries(tmp_path):
    save_catalog(tmp_path, DEMO_ACCOUNT, catalog())
    name = ".part-" + "a" * 32
    (tmp_path / name).write_bytes(b"unfinished")
    (tmp_path / "user.tmp").write_bytes(b"user")
    assert recovery_inventory(tmp_path)["temporary_files"] == [name]


# Controlla i totali distinti per risorse e file scaricati.
def test_totals_separate_resources_and_files(tmp_path):
    tasks = plan(catalog().resources, tmp_path, DEMO_ACCOUNT, Naming())
    report = Downloader(DemoHttp(), DEMO_ACCOUNT).run(tasks, tmp_path)
    assert report["resources"] == 3
    assert report["files"] == 3
    assert not report["partial"]
