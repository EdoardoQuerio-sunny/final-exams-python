"""Ripresa HTTP con ETag forte e pubblicazione atomica della copia completa."""

# Importa le librerie e i componenti necessari al modulo.
import hashlib
import os
import re
import stat
from urllib.parse import urlsplit

from .domain import FadError, identifier, stable_url


# Riprende un file parziale solo quando i controlli HTTP confermano la stessa versione.
def transfer(downloader, root, url, relative, old=None, expected_size=None):
    before = root.fingerprint(relative)
    if before and (not old or before != (old["size"], old["sha256"])):
        raise FadError("CONFLICT", "File locale modificato: conservato.")
    key = identifier(downloader.account.key + stable_url(url) + relative)
    partial, metadata = f".fad/partials/{key}.bin", f".fad/partials/{key}.json"
    saved = root.json(metadata, {})
    if not isinstance(saved, dict):
        raise FadError("STATE", "Metadati del trasferimento parziale non validi.")
    fingerprint = root.fingerprint(partial)
    resumable = (
        fingerprint
        and isinstance(saved.get("etag"), str)
        and re.fullmatch(r'"[^"\r\n]+"', saved["etag"])
        and list(fingerprint) == saved.get("fingerprint")
    )
    offset = fingerprint[0] if resumable else 0
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers.update({"Range": f"bytes={offset}-", "If-Range": saved["etag"]})
    elif before and old:
        if old.get("etag"):
            headers["If-None-Match"] = old["etag"]
        elif old.get("modified"):
            headers["If-Modified-Since"] = old["modified"]
    try:
        response = downloader.http.request(url, headers=headers)
    except FadError as exc:
        if offset and exc.code == "RANGE_NOT_SATISFIABLE":
            root.write_json(metadata, {})
            return transfer(downloader, root, url, relative, old, expected_size)
        raise
    with response:
        if response.status_code == 304:
            if before is None or root.fingerprint(relative) != before:
                raise FadError("CONFLICT", "HTTP 304 senza copia locale verificata.")
            return dict(old), "invariato"
        if "/login/" in urlsplit(response.url).path:
            raise FadError("AUTH_REQUIRED", "Sessione scaduta: accedere e ritentare.")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise FadError(
                "INVALID_CONTENT", "Compressione inattesa nel trasferimento riprendibile."
            )
        total = None
        if response.status_code == 206:
            match = re.fullmatch(
                r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", "")
            )
            if not offset or not match or response.headers.get("ETag") != saved["etag"]:
                raise FadError("INVALID_CONTENT", "Risposta Range non coerente.")
            start, end, total = map(int, match.groups())
            if start != offset or end != total - 1 or not start <= end < total:
                raise FadError("INVALID_CONTENT", "Intervallo HTTP non valido.")
        elif response.status_code == 200:
            offset = 0
        else:
            raise FadError("INVALID_CONTENT", "Stato HTTP inatteso.")
        etag = response.headers.get("ETag", "")
        length = response.headers.get("Content-Length")
        if length and not length.isdigit():
            raise FadError("INVALID_CONTENT", "Lunghezza HTTP non valida.")
        if total is None and length:
            total = int(length)
        if total is not None and (
            total > downloader.limits.file_bytes
            or expected_size is not None
            and total != expected_size
        ):
            raise FadError("LIMIT", "Dimensione remota non consentita o incoerente.")
        with root.parent(partial, create=True) as (fd, name):
            handle = os.open(
                name, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=fd
            )
            with os.fdopen(handle, "r+b") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise FadError("PATH", "Parziale non regolare.")
                if offset == 0:
                    stream.truncate(0)
                stream.seek(0)
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(256 * 1024), b""):
                    digest.update(chunk)
                if offset and (
                    os.fstat(stream.fileno()).st_size != offset
                    or digest.hexdigest() != saved["fingerprint"][1]
                ):
                    raise FadError("CONFLICT", "Parziale modificato durante la ripresa.")
                stream.seek(offset)
                size = offset
                try:
                    for chunk in downloader.http.chunks(response):
                        if size == 0 and (
                            "html" in response.headers.get("Content-Type", "").lower()
                            or chunk.lstrip().lower().startswith((b"<!doctype html", b"<html"))
                        ):
                            raise FadError("INVALID_CONTENT", "HTML inatteso nel download file.")
                        downloader.consume(len(chunk))
                        if size + len(chunk) > downloader.limits.file_bytes:
                            raise FadError("LIMIT", "File oltre il limite consentito.")
                        stream.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                finally:
                    stream.flush()
                    os.fsync(stream.fileno())
                    root.write_json(
                        metadata, {"etag": etag, "fingerprint": [size, digest.hexdigest()]}
                    )
                if (
                    (total is not None and size != total)
                    or (expected_size is not None and size != expected_size)
                    or (length and size - offset != int(length))
                ):
                    raise FadError("INVALID_CONTENT", "Trasferimento incompleto.")
                stream.seek(0)
                size, actual = root.write(
                    relative, iter(lambda: stream.read(256 * 1024), b""), expected=before
                )

        # Stato parziale invalidato dopo il commit; il file può essere riutilizzato come cache.
        root.write_json(metadata, {})
        try:
            root.remove(partial)
        except OSError:
            pass  # Il file completo è già pubblicato; resta solo cache non riutilizzabile.

        # Lo stato finale dipende dal confronto con il file presente prima della richiesta.
        if before == (size, actual):
            status = "invariato"
        elif old:
            status = "aggiornato"
        else:
            status = "scaricato"

        return {
            "path": relative,
            "size": size,
            "sha256": actual,
            "etag": etag or None,
            "modified": response.headers.get("Last-Modified"),
        }, status
