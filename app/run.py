"""Avvio da IDE: usare l'interprete dell'ambiente in cui è installato il progetto."""

# Importa le librerie e i componenti necessari al modulo.
from fad_downloader.cli import main

# Avvia lo script solo quando viene eseguito direttamente.
if __name__ == "__main__":
    raise SystemExit(main())
