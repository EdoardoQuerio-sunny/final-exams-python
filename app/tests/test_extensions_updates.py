import hashlib
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from fad_downloader.domain import FadError
from fad_downloader.updates import DEFAULT_REPOSITORY, Updater


def fixture_release():
    stream = BytesIO()
    with ZipFile(stream, "w") as wheel:
        wheel.writestr("fad_downloader-9.0.0.dist-info/METADATA",
                       "Metadata-Version: 2.1\nName: fad-downloader\nVersion: 9.0.0\n")
    data = stream.getvalue()
    name = "fad_downloader-9.0.0-py3-none-any.whl"
    release = {"tag_name": "v9.0.0", "assets": [{"name": name, "size": len(data),
               "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
               "browser_download_url": f"https://github.com/{DEFAULT_REPOSITORY}/releases/download/v9.0.0/{name}"}]}
    return release, data


def test_update_verifies_wheel_before_install_and_switches_after_success(tmp_path):
    updater = Updater(tmp_path)
    info, data = fixture_release()
    updater.fetch = lambda url, limit: json.dumps(info).encode() if "api.github.com" in url else data
    installed = []
    assert updater.check()["available"]
    result = updater.stage(install=lambda env, wheel: installed.append((env, wheel)))
    assert result["restart_required"] and len(installed) == 1
    active = updater.root.json("active.json")
    assert active["version"] == "9.0.0"
    assert installed[0][1].read_bytes() == data


def test_corrupt_update_and_failed_install_preserve_active_environment(tmp_path):
    updater = Updater(tmp_path)
    info, data = fixture_release()
    updater.root.write_json("active.json", {"environment": "old"})
    updater.fetch = lambda url, limit: json.dumps(info).encode() if "api.github.com" in url else b"tampered"
    with pytest.raises(FadError, match="Digest"):
        updater.stage(install=lambda env, wheel: pytest.fail("non deve installare"))
    assert updater.root.json("active.json")["environment"] == "old"
    updater.fetch = lambda url, limit: json.dumps(info).encode() if "api.github.com" in url else data

    def fail(env, wheel):
        raise FadError("UPDATE", "installazione fallita")
    with pytest.raises(FadError):
        updater.stage(install=fail)
    assert updater.root.json("active.json")["environment"] == "old"


def test_digest_required_and_rollback(tmp_path):
    updater = Updater(tmp_path)
    info, _ = fixture_release()
    info["assets"][0].pop("digest")
    updater.fetch = lambda url, limit: json.dumps(info).encode()
    with pytest.raises(FadError, match="digest"):
        updater.check()
    updater.root.write_json("active.json", {"environment": "new", "previous": "old"})
    assert updater.rollback()["restart_required"]
    assert updater.root.json("active.json")["environment"] == "old"


def test_update_rejects_foreign_hosts_without_network(tmp_path):
    updater = Updater(tmp_path)
    with pytest.raises(FadError, match="Host"):
        updater.fetch("https://evil.test/update.whl", 100)
