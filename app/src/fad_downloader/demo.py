"""Catalogo sintetico offline: nessuna connessione o credenziale reale."""

# Importa le librerie e i componenti necessari al modulo.
import time
from threading import Event

from .domain import Account, Catalog, Course, ORIGIN, Resource, identifier

# Contenuti sintetici usati dai client demo e dai test senza rete.
DATA = b"Esercizio dimostrativo FAD Downloader\nprint('Ciao Python')\n"
HTML = b'<html><div class="resourcecontent"><h2>Lezione demo</h2><p>Materiale sintetico offline.</p></div></html>'
QUIZ = b'<html><div class="que multichoice"><h2>Quanto fa 2 + 2?</h2><input type="radio" checked><label>4</label><input type="hidden" value="NON_ESPORTARE"><p>Esito: corretto</p></div></html>'


# Costruisce un piccolo catalogo locale per provare il programma senza rete.
def catalog():
    course = Course(1, "Python - corso dimostrativo", ORIGIN + "/course/view.php?id=1")
    resources = []
    for name, kind, url, size in [
        ("esercizio.py", "file", ORIGIN + "/pluginfile.php/1/demo/esercizio.py", len(DATA)),
        ("Lezione introduttiva", "page", ORIGIN + "/mod/page/view.php?id=2", None),
        ("Quiz - tentativo 1", "quiz_review", ORIGIN + "/mod/quiz/review.php?attempt=1", None),
    ]:
        resources.append(
            Resource(
                identifier(url),
                1,
                course.name,
                "Introduzione",
                len(resources) + 1,
                name,
                kind,
                url,
                size,
            )
        )
    return Catalog([course], resources)


# Riproduce una risposta HTTP usando soltanto i dati dimostrativi in memoria.
class DemoResponse:
    status_code = 200

    # Prepara una risposta o un client di prova con dati locali.
    def __init__(self, url):
        self.url = url
        self.headers = {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(DATA)),
        }
        self.fad_started = time.monotonic()

    # Rende la risposta demo utilizzabile in un blocco with.
    def __enter__(self):
        return self

    # Conclude il blocco with senza nascondere eventuali errori.
    def __exit__(self, *args):
        pass


# Offre l'interfaccia del client HTTP per provare i servizi senza connessione.
class DemoHttp:
    # Prepara una risposta o un client di prova con dati locali.
    def __init__(self, cancel=None):
        self.cancel = cancel or Event()

    # Restituisce i contenuti demo corrispondenti alla richiesta.
    def request(self, url, **kwargs):
        return DemoResponse(url)

    # Crea un client demo separato per i download paralleli.
    def clone(self):
        return DemoHttp(self.cancel)

    # Fornisce i dati demo con la stessa interfaccia del client HTTP.
    def chunks(self, response, limit=None):
        yield DATA

    # Restituisce una pagina demo in memoria.
    def document(self, url, **kwargs):
        return (QUIZ if "review.php" in url else HTML), url

    # Mantiene la stessa interfaccia di chiusura del client reale.
    def close(self):
        pass


# Account separato da quelli reali, riservato alla raccolta demo.
DEMO_ACCOUNT = Account(ORIGIN, "demo-offline")
