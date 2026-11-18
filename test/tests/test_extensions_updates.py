# Importa le librerie e i componenti necessari al modulo.
import hashlib
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from fad_downloader.domain import FadError
from fad_downloader.updates import DEFAULT_REPOSITORY, Updater


# Costruisce un pacchetto di aggiornamento locale con metadati e digest verificabili.
def fixture_release():
    stream = BytesIO()
    with ZipFile(stream, "w") as wheel:
        wheel.writestr(
            "fad_downloader-9.0.0.dist-info/METADATA",
            "Metadata-Version: 2.1\nName: fad-downloader\nVersion: 9.0.0\n",
        )
    data = stream.getvalue()
    name = "fad_downloader-9.0.0-py3-none-any.whl"
    release = {
        "tag_name": "v9.0.0",
        "assets": [
            {
                "name": name,
                "size": len(data),
                "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                "browser_download_url": f"https://github.com/{DEFAULT_REPOSITORY}/releases/download/v9.0.0/{name}",
            }
        ],
    }
    return release, data


# Verifica il pacchetto prima dell'installazione e il cambio ambiente solo dopo il successo.
def test_update_verifies_wheel_before_install_and_switches_after_success(tmp_path):
    updater = Updater(tmp_path)
    info, data = fixture_release()
    updater.fetch = lambda url, limit: (
        json.dumps(info).encode() if "api.github.com" in url else data
    )
    installed = []
    assert updater.check()["available"]
    result = updater.stage(install=lambda env, wheel: installed.append((env, wheel)))
    assert result["restart_required"] and len(installed) == 1
    active = updater.root.json("active.json")
    assert active["version"] == "9.0.0"
    assert installed[0][1].read_bytes() == data


# Controlla che un aggiornamento fallito conservi l'ambiente attivo.
def test_corrupt_update_and_failed_install_preserve_active_environment(tmp_path):
    updater = Updater(tmp_path)
    info, data = fixture_release()
    updater.root.write_json("active.json", {"environment": "old"})
    updater.fetch = lambda url, limit: (
        json.dumps(info).encode() if "api.github.com" in url else b"tampered"
    )
    with pytest.raises(FadError, match="Digest"):
        updater.stage(install=lambda env, wheel: pytest.fail("non deve installare"))
    assert updater.root.json("active.json")["environment"] == "old"
    updater.fetch = lambda url, limit: (
        json.dumps(info).encode() if "api.github.com" in url else data
    )

    # Simula un errore di installazione per controllare il mantenimento dell'ambiente attivo.
    def fail(env, wheel):
        raise FadError("UPDATE", "installazione fallita")

    with pytest.raises(FadError):
        updater.stage(install=fail)
    assert updater.root.json("active.json")["environment"] == "old"


# Verifica l'obbligo del digest e la selezione della versione precedente.
def test_digest_required_and_rollback(tmp_path):
    updater = Updater(tmp_path)
    info, _ = fixture_release()
    info["assets"][0].pop("digest")
    updater.fetch = lambda url, limit: json.dumps(info).encode()
    with pytest.raises(FadError, match="digest"):
        updater.check()
    updater.root.write_json("active.json", {"environment": "new", "previous": "old"})
    assert updater.rollback()["restart_required"]
    assert updater.root.json("active.json")["environment"] == "old"


# Controlla il rifiuto degli host estranei prima di effettuare richieste.
def test_update_rejects_foreign_hosts_without_network(tmp_path):
    updater = Updater(tmp_path)
    with pytest.raises(FadError, match="Host"):
        updater.fetch("https://evil.test/update.whl", 100)


# Verifica i requisiti delle dipendenze copiate nell'ambiente di aggiornamento.
def test_runtime_copy_checks_dependency_closure_and_ignores_inactive_extras(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path

    source = tmp_path / "source"
    source.mkdir()
    for name in ("alpha", "beta"):
        (source / f"{name}.py").write_text(f"VALUE = '{name}'")
    distributions = {
        "alpha": SimpleNamespace(
            version="1.0",
            metadata={"Name": "alpha"},
            requires=["beta>=2", "unused[extra]; python_version < '1'"],
            files=[Path("alpha.py"), Path("../bin/not-runtime")],
            locate_file=lambda item: source / item,
        ),
        "beta": SimpleNamespace(
            version="2.0",
            metadata={"Name": "beta"},
            requires=[],
            files=[Path("beta.py")],
            locate_file=lambda item: source / item,
        ),
    }
    monkeypatch.setattr(
        "fad_downloader.updates.metadata.distribution", lambda name: distributions[name]
    )
    library = tmp_path / "library"
    Updater.copy_dependencies(["alpha>=1"], library)
    assert {p.name for p in library.iterdir()} == {"alpha.py", "beta.py"}
    with pytest.raises(FadError, match="incompatibili"):
        Updater.copy_dependencies(["alpha>=2"], library)


# Controlla il ritorno all'ambiente base dopo il primo aggiornamento.
def test_first_update_can_roll_back_to_base_without_reapplying_auto_update(tmp_path):
    updater = Updater(tmp_path)
    info, data = fixture_release()
    updater.fetch = lambda url, limit: (
        json.dumps(info).encode() if "api.github.com" in url else data
    )
    updater.stage(install=lambda env, wheel: None)
    updater.automatic(True)
    updater.rollback()
    assert updater.root.json("active.json")["environment"] == "base"
    assert updater.root.json("automatic.json")["enabled"] is False
