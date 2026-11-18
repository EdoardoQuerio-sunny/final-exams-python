"""API Moodle ufficiali: token in memoria, capability discovery, scritture esplicite."""

# Importa le librerie e i componenti necessari al modulo.
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import time
from threading import Event

import requests

from .domain import Account, FadError, Limits, ORIGIN, check_cancel
from .network import PublicAdapter


# Funzioni ufficiali distinte per lettura e consegna dei compiti.
READ_FUNCTIONS = {
    "core_webservice_get_site_info",
    "core_course_get_contents",
    "core_enrol_get_users_courses",
    "mod_assign_get_assignments",
    "mod_assign_get_submission_status",
    "mod_quiz_get_quizzes_by_courses",
    "mod_quiz_get_user_attempts",
    "mod_quiz_get_attempt_review",
    "mod_book_get_books_by_courses",
    "mod_page_get_pages_by_courses",
    "mod_resource_get_resources_by_courses",
    "mod_folder_get_folders_by_courses",
}
WRITE_FUNCTIONS = {"mod_assign_save_submission", "mod_assign_submit_for_grading"}


# Converte dizionari e liste annidati nei parametri richiesti dalle API Moodle.
def flatten(values, prefix=""):
    result = {}
    if isinstance(values, list):
        entries = enumerate(values)
    else:
        entries = values.items()

    # Le strutture annidate vengono rilette dalla stessa funzione, aggiungendo
    # la chiave al prefisso richiesto da Moodle, ad esempio files[0][name].
    for key, value in entries:
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(value, (dict, list)):
            result.update(flatten(value, name))
        else:
            result[name] = int(value) if isinstance(value, bool) else value
    return result


# Conserva account, compito e impronte dei file preparati per l'upload.
@dataclass(frozen=True)
class UploadPlan:
    assignment_id: int
    account: str
    files: tuple[tuple[str, int, str], ...]
    paths: tuple[Path, ...] = field(repr=False)
    assignment_name: str = ""


# Gestisce le API ufficiali e controlla le funzioni autorizzate.
class MoodleAPI:
    # Valida il token e prepara una sessione HTTP con limiti e host controllati.
    def __init__(self, token, cancel=None, limits=None):
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9]{16,128}", token):
            raise FadError("AUTH_REQUIRED", "Token API Moodle non valido.")
        self._token = token
        self.cancel, self.limits = cancel or Event(), limits or Limits()
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.mount("https://", PublicAdapter(max_retries=0))
        self.account = None
        self.functions = set()
        self.adapters = {}

    # Chiude la connessione e rimuove il token dalla memoria del client.
    def close(self):
        self._token = None
        self.session.close()

    # Invia una richiesta alle API con limiti di tempo e controllo degli errori.
    def _post(self, path, data, files=None):
        check_cancel(self.cancel)
        if path not in {"/webservice/rest/server.php", "/webservice/upload.php"}:
            raise FadError("URL", "Endpoint API non consentito.")
        payload = dict(data, token=self._token) if files else dict(data, wstoken=self._token)
        started = time.monotonic()
        try:
            with self.session.post(
                ORIGIN + path,
                data=payload,
                files=files,
                allow_redirects=False,
                stream=True,
                timeout=(self.limits.timeout, self.limits.timeout),
            ) as response:
                if response.status_code != 200:
                    raise FadError("API", "API Moodle non disponibile; nessun retry automatico.")
                raw = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    check_cancel(self.cancel)
                    if time.monotonic() - started > self.limits.request_seconds:
                        raise FadError(
                            "LIMIT", "Tempo massimo API superato; verificare l'esito sul sito."
                        )
                    raw.extend(chunk)
                    if len(raw) > self.limits.document_bytes:
                        raise FadError("LIMIT", "Risposta API troppo grande.")
                result = json.loads(raw)
        except requests.RequestException:
            raise FadError(
                "NETWORK", "Esito API incerto: verificare sul sito prima di ritentare."
            ) from None
        except (ValueError, UnicodeError):
            raise FadError("API", "Risposta API Moodle non riconosciuta.") from None
        if isinstance(result, dict) and ("exception" in result or "error" in result):
            raise FadError(
                "API", "Operazione rifiutata da Moodle: controllare permessi e servizio."
            )
        return result

    # Verifica il metodo autorizzato prima di inviare i parametri a Moodle.
    def call(self, function, params=None, *, write=False):
        if function not in self.functions and function != "core_webservice_get_site_info":
            raise FadError("UNSUPPORTED", "Funzione non abilitata per questo token Moodle.")
        if function in WRITE_FUNCTIONS:
            if not write:
                raise FadError("CONFIRM", "Scrittura Moodle richiesta senza conferma esplicita.")
        elif function not in READ_FUNCTIONS and function not in self.adapters:
            raise FadError("UNSUPPORTED", "Nessun adapter di lettura registrato per la funzione.")
        data = flatten(params or {})
        data.update({"wsfunction": function, "moodlewsrestformat": "json"})
        return self._post("/webservice/rest/server.php", data)

    # Legge le funzioni disponibili e verifica l'identità dell'account remoto.
    def connect(self):
        info = self.call("core_webservice_get_site_info")
        try:
            if int(info["userid"]) <= 0 or info["siteurl"].rstrip("/") != ORIGIN:
                raise ValueError
            self.account = Account(ORIGIN, str(info["userid"]))
            self.functions = {item["name"] for item in info["functions"]}
        except (KeyError, TypeError, ValueError):
            raise FadError("ACCOUNT", "Identità API Moodle non verificabile.") from None
        return self.account

    # Registra un'integrazione solo per le funzioni ammesse dal server.
    def register_adapter(self, function):
        """Registrazione esplicita di una funzione di lettura da parte dell'utente."""
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]+", function)
            or function in WRITE_FUNCTIONS
            or function not in self.functions
        ):
            raise FadError("CONFIG", "Funzione adapter non disponibile o riservata.")
        self.adapters[function] = True

    # Controlla compito e file e prepara i dati da confermare per l'invio.
    def prepare_upload(self, assignment_id, paths):
        if self.account is None:
            raise FadError("AUTH_REQUIRED", "Connettere prima il token Moodle.")
        if type(assignment_id) is not int or assignment_id <= 0:
            raise FadError("CONFIG", "ID compito non valido (usare l'ID assignment, non il cmid).")
        required = {
            "mod_assign_save_submission",
            "mod_assign_get_submission_status",
            "mod_assign_get_assignments",
        }
        if not required <= self.functions:
            raise FadError("UNSUPPORTED", "Il servizio non abilita la consegna dei compiti.")
        status = self.call("mod_assign_get_submission_status", {"assignid": assignment_id})
        if status.get("warnings") or not status.get("lastattempt", {}).get("canedit", False):
            raise FadError(
                "ACCESS_DENIED", "La consegna non risulta modificabile da questo account."
            )
        assignments = self.call("mod_assign_get_assignments")

        # Cerca il primo compito con l'identificativo richiesto nei corsi accessibili.
        assignment = None
        for course in assignments.get("courses", []):
            for candidate in course.get("assignments", []):
                if candidate.get("id") == assignment_id:
                    assignment = candidate
                    break
            if assignment is not None:
                break
        if assignment is None:
            raise FadError("ACCESS_DENIED", "Compito non presente fra quelli accessibili al token.")

        # Legge solo le opzioni del plugin che gestisce la consegna di file.
        configs = {}
        for config in assignment.get("configs", []):
            if config.get("plugin") == "file" and config.get("subtype") == "assignsubmission":
                configs[config["name"]] = str(config["value"])
        if configs.get("enabled") != "1":
            raise FadError("UNSUPPORTED", "Questo compito non abilita il plugin di consegna file.")
        files, checked = [], []
        for value in paths:
            path = Path(value).expanduser().absolute()
            if path.is_symlink() or any(p.is_symlink() for p in path.parents) or not path.is_file():
                raise FadError("PATH", "Selezionare file regolari senza link simbolici.")
            size = path.stat().st_size
            if size > min(self.limits.file_bytes, 50 * 1024**2):
                raise FadError("LIMIT", "Upload oltre il limite di 50 MiB per file.")
            with path.open("rb") as stream:
                digest = (
                    hashlib.file_digest(stream, "sha256").hexdigest()
                    if hasattr(hashlib, "file_digest")
                    else None
                )
                if digest is None:
                    stream.seek(0)
                    digest = hashlib.sha256(stream.read()).hexdigest()
            files.append((path.name, size, digest))
            checked.append(path)
        if not files or len(files) > 50 or len({f[0] for f in files}) != len(files):
            raise FadError("CONFIG", "Selezionare da 1 a 50 file con nomi distinti.")
        if sum(f[1] for f in files) > 100 * 1024**2:
            raise FadError("LIMIT", "Upload oltre il limite totale di 100 MiB.")
        try:
            maxfiles = int(configs.get("maxfilesubmissions", 50))
            maxbytes = int(configs.get("maxsubmissionsizebytes", 0))
            if len(files) > maxfiles or maxbytes > 0 and any(f[1] > maxbytes for f in files):
                raise FadError("LIMIT", "File oltre i limiti configurati per il compito.")
        except (TypeError, ValueError):
            raise FadError("API", "Limiti del compito non riconosciuti.") from None
        return UploadPlan(
            assignment_id,
            self.account.key,
            tuple(files),
            tuple(checked),
            str(assignment.get("name", "")),
        )

    # Ricontrolla i file e il consenso prima delle operazioni di caricamento.
    def upload(self, plan, *, confirmed=False, submit=False, accept_statement=False):
        if not confirmed:
            raise FadError("CONFIRM", "Confermare il riepilogo prima di inviare file alla FAD.")
        if self.account is None or plan.account != self.account.key:
            raise FadError("ACCOUNT", "Il piano upload appartiene a un altro account.")
        if submit and "mod_assign_submit_for_grading" not in self.functions:
            raise FadError("UNSUPPORTED", "Consegna finale non abilitata per il token.")

        # Verifica tutti i file prima della prima scrittura remota.
        current = self.prepare_upload(plan.assignment_id, plan.paths)
        if current.files != plan.files or current.assignment_name != plan.assignment_name:
            raise FadError(
                "CONFLICT", "File modificati dopo l'anteprima: ripetere la preparazione."
            )
        payloads = []
        for path, (name, size, digest) in zip(plan.paths, plan.files):
            with path.open("rb") as stream:
                data = stream.read(size + 1)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise FadError("CONFLICT", "File modificato prima dell'upload.")
            payloads.append((name, data))
        itemid = 0
        for name, data in payloads:
            response = self._post(
                "/webservice/upload.php",
                {"itemid": itemid, "filepath": "/"},
                {"file_1": (name, data, "application/octet-stream")},
            )
            if (
                not isinstance(response, list)
                or len(response) != 1
                or not isinstance(response[0], dict)
                or response[0].get("error")
                or type(response[0].get("itemid")) is not int
                or response[0]["itemid"] <= 0
                or response[0].get("filename") != name
                or response[0].get("filesize") != len(data)
                or str(response[0].get("userid")) != self.account.user_id
            ):
                raise FadError("API", "Bozza upload non riconosciuta: verificare sul sito.")
            if itemid and response[0]["itemid"] != itemid:
                raise FadError("API", "Moodle ha cambiato la bozza: salvataggio non eseguito.")
            itemid = response[0]["itemid"]
        warnings = self.call(
            "mod_assign_save_submission",
            {"assignmentid": plan.assignment_id, "plugindata": {"files_filemanager": itemid}},
            write=True,
        )
        if warnings:
            raise FadError(
                "API", "Moodle ha segnalato problemi nel salvataggio: verificare sul sito."
            )
        if submit:
            result = self.call(
                "mod_assign_submit_for_grading",
                {"assignmentid": plan.assignment_id, "acceptsubmissionstatement": accept_statement},
                write=True,
            )
            if result:
                raise FadError("API", "Consegna finale con avvisi: controllare lo stato sul sito.")
        status = self.call("mod_assign_get_submission_status", {"assignid": plan.assignment_id})
        return {"saved": True, "submitted": submit, "files": len(plan.files), "status": status}
