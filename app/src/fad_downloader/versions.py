"""Versioni locali deduplicate, senza rimozione automatica."""

# Importa le librerie e i componenti necessari al modulo.
from copy import deepcopy
from datetime import datetime, timezone
import re
import uuid

from .domain import FadError
from .storage import SafeRoot, load_manifest


# Controlla che l'identificativo della risorsa sia utilizzabile nello storico.
def _key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise FadError("STATE", "Identificativo versione non valido.")
    return value


# Conserva file e allegati della versione prima di sostituirli.
def retain(root, resource_id, record):
    """Conserva file e asset prima di sostituire la generazione corrente."""
    index = f".fad/versions/{_key(resource_id)}.json"
    versions = root.json(index, [])
    snapshot = deepcopy(record)
    for item in [snapshot, *snapshot.get("assets", [])]:
        digest = _key(item["sha256"])
        obj = f".fad/objects/{digest}"
        expected = (item["size"], digest)
        if root.fingerprint(obj) != expected:
            with root.open_read(item["path"]) as stream:
                size, actual = root.write(obj, iter(lambda: stream.read(256 * 1024), b""))
            if (size, actual) != expected:
                raise FadError(
                    "CONFLICT", "Versione locale modificata: conservata senza sostituirla."
                )
        item["object"] = obj
    identity = [(i["path"], i["sha256"]) for i in [snapshot, *snapshot.get("assets", [])]]
    if not any(v["identity"] == [list(i) for i in identity] for v in versions):
        versions.append(
            {
                "created": datetime.now(timezone.utc).isoformat(),
                "identity": identity,
                "record": snapshot,
            }
        )
        root.write_json(index, versions)


# Legge lo storico delle versioni salvate per la risorsa.
def list_versions(workspace, resource_id):
    root = SafeRoot(workspace)
    return root.json(f".fad/versions/{_key(resource_id)}.json", [])


# Verifica le impronte della versione scelta prima di ripristinarla.
def restore_version(workspace, account, resource_id, number):
    root = SafeRoot(workspace)
    with root.lock():
        manifest = load_manifest(root, account)
        versions = list_versions(workspace, resource_id)
        if type(number) is not int or not 1 <= number <= len(versions):
            raise FadError("CONFIG", "Numero versione non disponibile.")
        snapshot = deepcopy(versions[number - 1]["record"])

        # Il ripristino crea una copia separata: non sovrascrive modifiche dell'utente.
        prefix = f"Versioni_ripristinate/{resource_id}/{number}_{uuid.uuid4().hex}"
        for item in [snapshot, *snapshot.get("assets", [])]:
            obj = f".fad/objects/{_key(item['sha256'])}"
            if root.fingerprint(obj) != (item["size"], item["sha256"]):
                raise FadError("INTEGRITY", "Oggetto storico mancante o corrotto.")
            item["object"] = obj
        paths = []
        for item in [snapshot, *snapshot.get("assets", [])]:
            target = prefix + "/" + item["path"]
            with root.open_read(item["object"]) as stream:
                root.write(target, iter(lambda: stream.read(256 * 1024), b""), expected=None)
            paths.append(target)
        return {
            "resource_id": resource_id,
            "version": number,
            "paths": paths,
            "account": manifest["account"],
        }
