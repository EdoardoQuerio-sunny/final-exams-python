"""GitHub Releases: wheel verificata, installazione isolata, rollback al riavvio."""

# Importa le librerie e i componenti necessari al modulo.
import hashlib
import json
import os
from pathlib import Path
import re

# Interpreti locali verificati, argv senza shell.
import subprocess  # nosec B404
import sys
import shutil
from importlib import metadata
from email.parser import Parser
import time
from urllib.parse import urlsplit
import uuid
import venv

import requests
from packaging.requirements import Requirement

from . import __version__
from .domain import FadError
from .network import PublicAdapter
from .state import config_root
from .storage import SafeRoot


# Repository predefinito e host ammessi per scaricare le release.
DEFAULT_REPOSITORY = "edoardoquerio-pixel/final-exams-python"
DOWNLOAD_HOSTS = {
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


# Controlla il formato della versione e ricava i tre numeri da confrontare.
def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"v?\d+\.\d+\.\d+", value):
        raise FadError("UPDATE", "La release deve avere una versione stabile X.Y.Z.")
    return tuple(map(int, value.lstrip("v").split(".")))


# Verifica le release e prepara ambienti separati per aggiornamenti e ripristino.
class Updater:
    # Controlla il repository e prepara la directory degli aggiornamenti.
    def __init__(self, directory=None, repository=DEFAULT_REPOSITORY):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise FadError("CONFIG", "Repository GitHub non valido.")
        self.repository = repository
        self.root = SafeRoot(directory or config_root() / "updates", create=True)

    # Scarica dagli host GitHub ammessi verificando redirect, tempo e dimensione.
    def fetch(self, url, limit):
        session = requests.Session()
        session.trust_env = False
        session.mount("https://", PublicAdapter(max_retries=0))
        started = time.monotonic()
        try:
            for _ in range(6):
                parts = urlsplit(url)
                if (
                    parts.scheme != "https"
                    or parts.hostname not in DOWNLOAD_HOSTS
                    or parts.port not in (None, 443)
                    or parts.username
                    or parts.password
                ):
                    raise FadError("UPDATE", "Host aggiornamenti non consentito.")
                with session.get(
                    url,
                    timeout=(10, 30),
                    stream=True,
                    allow_redirects=False,
                    headers={"Accept": "application/vnd.github+json"},
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        from urllib.parse import urljoin

                        url = urljoin(url, response.headers.get("Location", ""))
                        continue
                    if response.status_code != 200:
                        raise FadError(
                            "UPDATE", "Release non disponibile nel repository configurato."
                        )
                    data = bytearray()
                    for chunk in response.iter_content(64 * 1024):
                        data.extend(chunk)
                        if len(data) > limit or time.monotonic() - started > 300:
                            raise FadError(
                                "LIMIT", "Aggiornamento oltre i limiti di dimensione o tempo."
                            )
                    return bytes(data)
            raise FadError("UPDATE", "Troppi redirect negli aggiornamenti.")
        except requests.RequestException:
            raise FadError("UPDATE", "Connessione agli aggiornamenti non riuscita.") from None
        finally:
            session.close()

    # Cerca una release stabile con wheel compatibile e digest SHA256 verificabile.
    def check(self):
        try:
            info = json.loads(
                self.fetch(
                    f"https://api.github.com/repos/{self.repository}/releases/latest", 2 * 1024**2
                )
            )
            tag = info["tag_name"]
            available = version(tag)
            if info.get("draft") or info.get("prerelease"):
                raise ValueError

            # Cerca un solo pacchetto della versione richiesta tra gli allegati della release.
            expected_name = f"fad_downloader-{tag.lstrip('v')}-py3-none-any.whl"
            wheels = []
            for asset in info["assets"]:
                if asset["name"] == expected_name:
                    wheels.append(asset)
            if len(wheels) != 1:
                raise ValueError
            asset = wheels[0]
            digest = asset.get("digest", "")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise ValueError
            url = asset["browser_download_url"]
            expected = (
                f"https://github.com/{self.repository}/releases/download/{tag}/{asset['name']}"
            )
            if (
                url != expected
                or type(asset["size"]) is not int
                or not 0 < asset["size"] <= 100 * 1024**2
            ):
                raise ValueError
            return {
                "version": tag.lstrip("v"),
                "available": available > version(__version__),
                "url": url,
                "sha256": digest[7:],
                "size": asset["size"],
                "name": asset["name"],
            }
        except (ValueError, KeyError, TypeError):
            raise FadError(
                "UPDATE", "Release priva di wheel compatibile e digest SHA256 verificabile."
            ) from None

    # Verifica la wheel e prepara l'ambiente prima di selezionarlo per il prossimo avvio.
    def stage(self, release=None, install=None):
        release = release or self.check()
        if not release["available"]:
            return {"updated": False}

        # Anche i metadati passati dal chiamante sono confrontati con il repository.
        trusted = self.check()
        if release != trusted:
            raise FadError("UPDATE", "La release è cambiata: ripetere il controllo.")
        data = self.fetch(release["url"], 100 * 1024**2)
        if len(data) != release["size"] or hashlib.sha256(data).hexdigest() != release["sha256"]:
            raise FadError("INTEGRITY", "Digest o dimensione della wheel non corrispondenti.")
        from zipfile import BadZipFile, ZipFile
        from io import BytesIO

        try:
            with ZipFile(BytesIO(data)) as wheel:
                names = wheel.namelist()
                metadata = [n for n in names if n.endswith(".dist-info/METADATA")]
                if (
                    len(metadata) != 1
                    or any(
                        n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/")
                        for n in names
                    )
                    or sum(i.file_size for i in wheel.infolist()) > 250 * 1024**2
                    or wheel.getinfo(metadata[0]).file_size > 1024**2
                ):
                    raise ValueError
                text = wheel.read(metadata[0]).decode()
                if (
                    "\nName: fad-downloader\n" not in "\n" + text
                    or f"\nVersion: {release['version']}\n" not in "\n" + text
                ):
                    raise ValueError
        except (BadZipFile, ValueError, UnicodeError):
            raise FadError("UPDATE", "Metadati della wheel non validi.") from None
        with self.root.lock():
            generation = release["version"] + "-" + uuid.uuid4().hex
            wheel_path = "packages/" + release["name"]
            self.root.write(wheel_path, [data])
            destination = self.root.root / "environments" / generation

            # Percorso validato prima di affidarlo a venv/pip.
            with self.root.parent(f"environments/{generation}/placeholder", create=True):
                pass
            if install:
                install(destination, self.root.root / wheel_path)
            else:
                self.install(destination, self.root.root / wheel_path)
            previous = self.root.json("active.json", {})
            active = {
                "version": release["version"],
                "environment": generation,
                "previous": previous.get("environment") or "base",
            }
            self.root.write_json("active.json", active)
            return {"updated": True, "version": release["version"], "restart_required": True}

    # Installa la wheel con l'interprete dell'ambiente appena creato.
    @staticmethod
    def install(destination, wheel):
        venv.EnvBuilder(with_pip=True).create(destination)
        python = destination / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        library = destination / (
            "Lib/site-packages"
            if os.name == "nt"
            else f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages"
        )
        from zipfile import ZipFile

        with ZipFile(wheel) as archive:
            name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
            requirements = (
                Parser().parsestr(archive.read(name).decode()).get_all("Requires-Dist", [])
            )
        Updater.copy_dependencies(requirements, library)
        environment = dict(os.environ)
        environment.pop("PYTHONPATH", None)
        environment.pop("PYTHONHOME", None)
        commands = [
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                "--ignore-installed",
                str(wheel),
            ],
            [str(python), "-m", "pip", "check"],
            [
                str(python),
                "-c",
                "import fad_downloader,sys; from pathlib import Path; "
                "assert Path(fad_downloader.__file__).is_relative_to(Path(sys.prefix))",
            ],
            [str(python), "-m", "fad_downloader", "--version"],
        ]
        try:
            for command in commands:
                subprocess.run(
                    command,
                    check=True,
                    stdout=subprocess.PIPE,  # nosec B603
                    stderr=subprocess.PIPE,
                    timeout=180,
                    env=environment,
                )
        except (subprocess.SubprocessError, OSError):
            raise FadError(
                "UPDATE", "Installazione isolata fallita: versione attiva conservata."
            ) from None

    # Copia le dipendenze già disponibili e ne verifica i requisiti.
    @staticmethod
    def copy_dependencies(requirements, library):
        """Copia solo la chiusura runtime già installata; nessun indice di rete."""
        pending, copied = list(requirements), set()
        while pending:
            requirement = Requirement(pending.pop())
            if requirement.marker and not requirement.marker.evaluate():
                continue
            if requirement.url or requirement.extras:
                raise FadError("UPDATE", "Dipendenza URL/extra richiede installazione esplicita.")
            try:
                distribution = metadata.distribution(requirement.name)
                if not requirement.specifier.contains(distribution.version):
                    raise FadError(
                        "UPDATE", "Dipendenze installate incompatibili con la nuova release."
                    )
                name = distribution.metadata["Name"].lower().replace("_", "-")
                if name in copied:
                    continue
                copied.add(name)
                files = distribution.files
                if not files:
                    raise FadError(
                        "UPDATE", "Dipendenza priva di inventario: reinstallare la base."
                    )
                pending.extend(distribution.requires or [])
                for item in files:
                    relative = Path(str(item))

                    # Script e risorse esterni a site-packages non servono al runtime.
                    if (
                        relative.is_absolute()
                        or ".." in relative.parts
                        or relative.suffix == ".pyc"
                    ):
                        continue
                    source = Path(distribution.locate_file(item))
                    if not source.is_file():
                        continue
                    target = library / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
            except metadata.PackageNotFoundError:
                raise FadError(
                    "UPDATE", "Dipendenza nuova assente: aggiornare esplicitamente la base."
                ) from None

    # Seleziona l'ambiente precedente per il prossimo avvio.
    def rollback(self):
        with self.root.lock():
            active = self.root.json("active.json", {})
            previous = active.get("previous")
            if not previous:
                raise FadError("UPDATE", "Nessuna versione precedente da riattivare.")
            self.root.write_json(
                "active.json", {"environment": previous, "previous": active["environment"]}
            )
            self.root.write_json(
                "automatic.json", {"enabled": False, "repository": self.repository}
            )
            return {"restart_required": True}

    # Salva la preferenza per il controllo automatico degli aggiornamenti.
    def automatic(self, enabled):
        with self.root.lock():
            self.root.write_json(
                "automatic.json", {"enabled": bool(enabled), "repository": self.repository}
            )
        return {"automatic": bool(enabled), "requires_launcher": "fad-launch"}


# Avvia la versione selezionata, gestendo aggiornamento automatico e ripristino.
def launch():
    updater = Updater()
    settings = updater.root.json("automatic.json", {})
    if settings.get("enabled"):
        try:
            updater = Updater(repository=settings.get("repository", DEFAULT_REPOSITORY))
            updater.stage()
        except FadError as exc:
            print(str(exc), file=sys.stderr)
    active = updater.root.json("active.json", {})
    environment = active.get("environment")
    if environment == "base":
        environment = None
    if environment:
        if not re.fullmatch(r"\d+\.\d+\.\d+-[0-9a-f]{32}", environment):
            raise FadError("UPDATE", "Ambiente aggiornamento non valido.")
        suffix = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        with updater.root.open_read(f"environments/{environment}/{suffix}"):
            pass
        python = updater.root.root / "environments" / environment / suffix
        environment_vars = dict(os.environ)
        environment_vars.pop("PYTHONPATH", None)
        environment_vars.pop("PYTHONHOME", None)
        command = [str(python), "-m", "fad_downloader", *sys.argv[1:]]
        return subprocess.call(command, env=environment_vars)  # nosec B603
    from .cli import main

    return main()
