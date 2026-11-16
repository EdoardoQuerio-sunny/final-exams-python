# Test e prove

Tutto il materiale di verifica del progetto è raccolto qui:

| Cartella | Contenuto |
|---|---|
| `tests/` | Suite automatica pytest e configurazione delle fixture |
| `scripts/` | Collaudi Windows/Linux, smoke test, benchmark, demo e diagnosi FAD |
| `artifacts/` | Risultati, log, cache, pacchetti, ambienti temporanei e dati privati di prova |
| `examples/` | Report PDF dimostrativo |
| `previews/` | Anteprima GUI e immagini di anteprima del documento |

`requirements-linux-tested.txt` registra il runtime Linux provato. Gli artefatti
generati e i database di prova sono esclusi da Git; i file storici già versionati
conservano la loro tracciabilità. I vecchi collaudi sono archiviati senza riscriverne
contenuti e riferimenti interni: gli script da eseguire sono quelli in `scripts/`.

Il codice dell'applicazione rimane in `app/src/`. L'ambiente Python usato per
l'avvio Windows rimane `app/.venv-verifica/`; i nuovi ambienti dedicati ai collaudi
Linux vengono creati sotto `test/.venv-*`.

## Suite automatica

Dalla directory principale del progetto, su Windows:

```powershell
& ./app/.venv-verifica/Scripts/python.exe -B -m pytest -q
```

La configurazione principale è `pytest.ini`, nella root del progetto. I temporanei
pytest vengono creati sotto `test/artifacts/`; `--basetemp` permette di scegliere
esplicitamente un filesystem POSIX per le prove Linux sui permessi.

Pipeline completa Windows (test, Ruff, Bandit, dipendenze, build e smoke):

```powershell
powershell -ExecutionPolicy Bypass -File ./test/scripts/check_windows.ps1
```

Linux:

```bash
bash test/scripts/check_linux.sh
bash test/scripts/check_release.sh
```

Il collaudo avanzato `check_production_linux.sh --mount UTENTE --compat` richiede
root per il solo mount temporaneo sotto `test/artifacts/`, esegue le prove come
utente ordinario e usa il bundle in `test/artifacts/.verification-artifacts/`.

## Altri strumenti

```powershell
& ./app/.venv-verifica/Scripts/python.exe -B ./test/scripts/smoke_release.py
& ./app/.venv-verifica/Scripts/python.exe -B ./test/scripts/create_demo_archive.py
```

`preview_gui.py` cattura una schermata demo; `stress_acceptance.py` misura il carico
su dati sintetici. Gli script `live_acceptance.py`, `live_scan_diagnostics.py` e
`verify_fad_integrity.py` accedono invece alla FAD reale e leggono internamente
`app/.env`: eseguirli solo per un collaudo reale deliberato. Non fanno parte della
suite automatica offline.

Il database reale resta `data/archive.sqlite3`; il demo usa
`test/artifacts/data/demo.sqlite3`. I dati di collaudo non devono essere pubblicati.
