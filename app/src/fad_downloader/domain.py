"""Contratti condivisi tra interfaccia, adapter Moodle e servizi."""

# Importa le librerie e i componenti necessari al modulo.
from dataclasses import dataclass, field
from threading import Event
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import hashlib
import re

# Sito Moodle previsto e tipi di risorsa supportati dai servizi di download.
ORIGIN = "https://fad.its-ictpiemonte.it"
SUPPORTED_RESOURCE_KINDS = {"file", "page", "book", "quiz_review"}


# Rappresenta un errore con codice e messaggio controllati per l'utente.
class FadError(Exception):
    """Errore pubblico: messaggio controllato, mai URL o eccezioni con segreti."""

    # Associa un codice controllabile al messaggio di errore mostrato all'utente.
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# Interrompe l'operazione quando l'utente ha richiesto l'annullamento.
def check_cancel(cancel: Event) -> None:
    if cancel.is_set():
        raise FadError("CANCELLED", "Operazione annullata.")


# Rimuove i parametri temporanei per riconoscere la stessa risorsa tra scansioni.
def stable_url(url: str) -> str:
    parts = urlsplit(url)

    # Mantiene i parametri utili all'identità della risorsa ed esclude i segreti.
    query = []
    for name, value in parse_qsl(parts.query):
        if name.casefold() not in {"token", "sesskey", "forcedownload"}:
            query.append((name, value))
    query.sort()
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


# Calcola un identificativo SHA256 ripetibile a partire dal testo ricevuto.
def identifier(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# Pulisce il nome del corso prima di mostrarlo o usarlo nei percorsi locali.
def course_display_name(value: str) -> str:
    """Omette il codice della classe dai nomi locali, anche nei cataloghi salvati."""
    cleaned = re.sub(r"(?<!\w)D68444-15-2025(?!\w)", "", value)
    if cleaned == value:
        return value
    return re.sub(r"\s+", " ", cleaned).strip(" \t-–—_:|/()[]") or value


# Identifica un account sul sito Moodle.
# dataclass genera il costruttore a partire dai campi. frozen=True impedisce
# modifiche accidentali ai dati dopo la creazione dell'oggetto.
@dataclass(frozen=True)
class Account:
    origin: str
    user_id: str

    # Distingue gli account combinando il sito Moodle e l'identificativo utente.
    @property
    def key(self) -> str:
        return identifier(f"{self.origin}:{self.user_id}")


# Conserva i metadati di un corso visibile all'utente.
@dataclass(frozen=True)
class Course:
    id: int
    name: str
    url: str

    # Normalizza il nome del corso anche quando proviene da un catalogo salvato.
    def __post_init__(self):
        object.__setattr__(self, "name", course_display_name(self.name))


# Descrive una sezione del corso e la sua disponibilità.
@dataclass(frozen=True)
class Section:
    id: str
    course_id: int
    name: str
    index: int
    available: bool = True


# Raccoglie i metadati di un file o di un'attività Moodle.
@dataclass(frozen=True)
class Resource:
    id: str
    course_id: int
    course: str
    section: str
    activity_id: int
    name: str
    kind: str
    url: str = field(repr=False)
    size: int | None = None
    subfolder: str = ""
    section_index: int = 0
    activity_name: str = ""
    attempt_id: str = ""
    section_id: str = ""

    # Normalizza il nome del corso associato alla risorsa.
    def __post_init__(self):
        object.__setattr__(self, "course", course_display_name(self.course))


# Raggruppa corsi, sezioni, risorse e avvisi della scansione.
@dataclass
class Catalog:
    courses: list[Course] = field(default_factory=list)
    resources: list[Resource] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)


# Associa una risorsa alla destinazione locale prevista.
@dataclass(frozen=True)
class Task:
    resource: Resource
    relative: str


# Conserva l'esito di una singola operazione di download.
@dataclass
class Result:
    resource_id: str
    name: str
    status: str
    path: str = ""
    message: str = ""


# Raccoglie i modelli di nomi scelti per le cartelle della raccolta.
@dataclass(frozen=True)
class Naming:
    course: str = "{course_id}_{course_name}"
    section: str = "{section_name}"
    materials: str = "Materiali"
    quizzes: str = "Test"
    activity: str = "{activity_id}_{activity_name}"


# Definisce i limiti massimi di tempo, dimensioni e numero di risorse.
@dataclass(frozen=True)
class Limits:
    document_bytes: int = 20 * 1024**2
    file_bytes: int = 2 * 1024**3
    run_bytes: int = 10 * 1024**3
    pages: int = 10000
    timeout: int = 10
    request_seconds: int = 300

    # Rifiuta limiti negativi, tipi errati o valori oltre i massimi consentiti.
    def __post_init__(self):
        for name, value in self.__dict__.items():
            if type(value) is not int or value <= 0:
                raise FadError("CONFIG", f"Limite {name} non valido.")
        if (
            self.document_bytes > 100 * 1024**2
            or self.file_bytes > 20 * 1024**3
            or self.run_bytes > 100 * 1024**3
            or self.pages > 100000
            or self.timeout > 60
            or self.request_seconds > 3600
        ):
            raise FadError("CONFIG", "Limiti oltre il massimo consentito.")
