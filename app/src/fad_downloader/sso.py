"""SSO delegato al browser e riuso esplicito della sola sessione Moodle."""

# Importa le librerie e i componenti necessari al modulo.
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit
import webbrowser


from .domain import Account, FadError, ORIGIN
from .moodle import soup_document


# Apre il sito FAD nel browser per l'accesso con il provider dell'utente.
def open_login():
    return webbrowser.open(ORIGIN + "/login/index.php", new=2)


# Controlla i cookie importati e verifica l'account sulla FAD.
def import_session(http, cookie_file):
    path = Path(cookie_file)
    if path.is_symlink() or path.stat().st_size > 64 * 1024:
        raise FadError("PATH", "File sessione non consentito.")
    if os.name == "posix" and path.stat().st_mode & 0o077:
        raise FadError("PATH", "Proteggere il file sessione con permessi 600.")
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
            raise ValueError
        host = urlsplit(ORIGIN).hostname
        selected = [v for v in values if v.get("name") == "MoodleSession"]
        if len(selected) != 1:
            raise ValueError
        cookie = selected[0]
        if (
            cookie.get("domain", "").lstrip(".") != host
            or cookie.get("secure") is not True
            or not isinstance(cookie.get("value"), str)
            or not cookie["value"]
            or any(c in cookie["value"] for c in "\r\n;")
            or cookie.get("expirationDate", time.time() + 60) <= time.time()
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise FadError(
            "AUTH_REQUIRED", "Esportazione JSON della sessione Moodle non valida."
        ) from None
    http.session.cookies.clear()
    http.session.cookies.set("MoodleSession", cookie["value"], domain=host, path="/", secure=True)
    try:
        raw, final = http.document(ORIGIN + "/my/")
        soup = soup_document(raw, final)
        if not soup.select_one('a[href*="/login/logout.php"]'):
            raise FadError("AUTH_REQUIRED", "Sessione browser non autenticata.")
        import re

        match = re.search(r'["\']userid["\']\s*:\s*(\d+)', str(soup))
        if not match or int(match.group(1)) <= 0:
            raise FadError("ACCOUNT", "Identità della sessione SSO non verificabile.")
        sesskey = re.search(r'["\']sesskey["\']\s*:\s*["\']([^"\']+)', str(soup))
        http.sso_sesskey = sesskey.group(1) if sesskey else None
        usertext = soup.select_one(".usermenu .usertext")
        http.sso_username = usertext.get_text(" ", strip=True) if usertext else match.group(1)
        return Account(ORIGIN, match.group(1))
    except Exception:
        http.session.cookies.clear()
        raise


# Restituisce la struttura del file previsto per importare una sessione browser.
def session_cookie_template():
    """Schema per l'esportazione dal browser, nessun segreto precompilato."""
    return [
        {"name": "MoodleSession", "value": "", "domain": urlsplit(ORIGIN).hostname, "secure": True}
    ]
