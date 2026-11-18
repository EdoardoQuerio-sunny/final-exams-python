"""Cattura locale facoltativa della demo per la verifica visiva su Windows."""

# Importa le librerie e i componenti necessari al modulo.
import tkinter as tk
from pathlib import Path
from PIL import ImageGrab
from fad_downloader.gui import App

# Apre la finestra demo da usare per la cattura locale.
window = tk.Tk()
app = App(window, demo=True)


# Salva un'immagine della finestra demo e conclude l'anteprima.
def capture():
    window.update_idletasks()
    x, y = window.winfo_rootx(), window.winfo_rooty()
    try:
        ImageGrab.grab(bbox=(x, y, x + window.winfo_width(), y + window.winfo_height())).save(
            Path(__file__).resolve().parents[1] / "previews/gui-preview.png"
        )
    except OSError:
        print(
            "Cattura non disponibile: desktop non accessibile. La verifica GUI automatica resta nei test."
        )
    finally:
        if app.db_session:
            app.archive.logout(app.db_session)
        app.pool.shutdown(wait=True)
        window.destroy()


# Attende il disegno della finestra prima di salvare la cattura.
window.after(1500, capture)
window.mainloop()
