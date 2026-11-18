# Importa le librerie e i componenti necessari al modulo.
import socket
from pathlib import Path
import uuid

import pytest


# Sposta i file temporanei delle prove sotto test/artifacts con una directory distinta.
def pytest_configure(config):
    if config.option.basetemp is None:
        artifacts = Path(__file__).resolve().parents[1] / "artifacts"
        artifacts.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = str(artifacts / ("pytest-" + uuid.uuid4().hex[:12]))


# Isola preferenze, credenziali e database per non usare i dati personali durante le prove.
@pytest.fixture(autouse=True)
def isolated_preferences(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("FAD_DATABASE_DIR", str(tmp_path / "database"))
    from fad_downloader.observability import configure

    configure(enabled=False)
    yield
    configure(enabled=False)


# Blocca le connessioni esterne per mantenere le prove ripetibili e locali.
@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    # Segnala come errore una connessione esterna tentata durante la prova.
    def blocked(*args, **kwargs):
        raise AssertionError("Rete reale vietata nei test automatici")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
