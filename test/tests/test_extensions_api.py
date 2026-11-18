# Importa le librerie e i componenti necessari al modulo.
import json
from unittest.mock import Mock

import pytest

from fad_downloader.domain import FadError, ORIGIN
from fad_downloader.moodle_api import MoodleAPI, READ_FUNCTIONS, WRITE_FUNCTIONS, flatten
from fad_downloader.network import HttpClient
from fad_downloader.sso import import_session


# Simula il componente necessario alla prova con dati controllati.
class FakeAPI(MoodleAPI):
    # Prepara i dati della risposta o del client simulato usato nella prova.
    def __init__(self):
        super().__init__("a" * 32)
        self.calls = []
        self.canedit = True

    # Simula le risposte API senza contattare il sito Moodle.
    def _post(self, path, data, files=None):
        self.calls.append((path, data, files))
        function = data.get("wsfunction")
        if function == "core_webservice_get_site_info":
            return {
                "siteurl": ORIGIN,
                "userid": 42,
                "functions": [
                    {"name": f} for f in READ_FUNCTIONS | WRITE_FUNCTIONS | {"local_demo_read"}
                ],
            }
        if function == "mod_assign_get_submission_status":
            return {"lastattempt": {"canedit": self.canedit}, "warnings": []}
        if function == "mod_assign_get_assignments":
            return {
                "courses": [
                    {
                        "assignments": [
                            {
                                "id": 12,
                                "name": "Compito sintetico",
                                "configs": [
                                    {
                                        "plugin": "file",
                                        "subtype": "assignsubmission",
                                        "name": "enabled",
                                        "value": "1",
                                    }
                                ],
                            }
                        ]
                    }
                ]
            }
        if path == "/webservice/upload.php":
            name, data, _ = files["file_1"]
            return [{"itemid": 123, "filename": name, "filesize": len(data), "userid": "42"}]
        return []


# Verifica consenso e controlli sui file prima delle operazioni di consegna.
def test_upload_requires_consent_checks_files_and_separates_final_submit(tmp_path):
    path = tmp_path / "solution.py"
    path.write_bytes(b"print(42)")
    api = FakeAPI()
    api.connect()
    plan = api.prepare_upload(12, [path])
    assert not any(c[2] for c in api.calls)
    with pytest.raises(FadError, match="Confermare"):
        api.upload(plan)
    result = api.upload(plan, confirmed=True)
    assert result["saved"] and not result["submitted"]
    assert not any(c[1].get("wsfunction") == "mod_assign_submit_for_grading" for c in api.calls)
    save = next(c for c in api.calls if c[1].get("wsfunction") == "mod_assign_save_submission")
    assert save[1]["plugindata[files_filemanager]"] == 123
    result = api.upload(plan, confirmed=True, submit=True, accept_statement=True)
    assert result["submitted"]
    assert any(c[1].get("acceptsubmissionstatement") == 1 for c in api.calls)
    api.close()


# Controlla che file modificati e compiti bloccati impediscano il caricamento.
def test_modified_files_and_locked_assignment_never_upload(tmp_path):
    path = tmp_path / "solution.py"
    path.write_bytes(b"original")
    api = FakeAPI()
    api.connect()
    plan = api.prepare_upload(12, [path])
    path.write_bytes(b"changed")
    with pytest.raises(FadError, match="modificati"):
        api.upload(plan, confirmed=True)
    assert not any(c[2] for c in api.calls)
    api.canedit = False
    with pytest.raises(FadError, match="modificabile"):
        api.prepare_upload(12, [path])


# Verifica il controllo delle funzioni disponibili prima di registrare un'integrazione.
def test_capability_and_plugin_registration():
    api = FakeAPI()
    api.connect()
    with pytest.raises(FadError, match="adapter"):
        api.call("local_demo_read")
    api.register_adapter("local_demo_read")
    assert api.call("local_demo_read") == []
    with pytest.raises(FadError):
        api.register_adapter("mod_assign_save_submission")
    with pytest.raises(FadError, match="conferma"):
        api.call("mod_assign_save_submission")
    api.functions.clear()
    with pytest.raises(FadError, match="abilitata"):
        api.call("mod_assign_get_assignments")


# Controlla che le chiamate API rifiutino i redirect ed evitino invii ripetuti.
def test_api_transport_disallows_redirects_and_does_not_retry():
    api = MoodleAPI("a" * 32)
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.status_code = 302
    api.session.post = Mock(return_value=response)
    with pytest.raises(FadError, match="retry"):
        api.connect()
    assert api.session.post.call_count == 1
    kwargs = api.session.post.call_args.kwargs
    assert kwargs["allow_redirects"] is False
    assert kwargs["data"]["wstoken"] == "a" * 32
    api.close()


# Verifica che l'importazione SSO rifiuti cookie di altri siti o non sicuri.
@pytest.mark.parametrize("domain,secure", [("evil.test", True), ("fad.its-ictpiemonte.it", False)])
def test_sso_rejects_foreign_or_insecure_cookies(tmp_path, domain, secure):
    path = tmp_path / "session.json"
    path.write_text(
        json.dumps(
            [
                {
                    "name": "MoodleSession",
                    "value": "session-secret",
                    "domain": domain,
                    "secure": secure,
                }
            ]
        )
    )
    path.chmod(0o600)
    http = HttpClient()
    with pytest.raises(FadError):
        import_session(http, path)
    assert not http.session.cookies
    http.close()


# Controlla l'account remoto e la rimozione dei cookie dopo una verifica fallita.
def test_sso_verifies_remote_account_and_clears_failed_cookie(tmp_path):
    path = tmp_path / "session.json"
    path.write_text(
        json.dumps(
            [
                {
                    "name": "MoodleSession",
                    "value": "session-secret",
                    "domain": "fad.its-ictpiemonte.it",
                    "secure": True,
                }
            ]
        )
    )
    path.chmod(0o600)
    http = HttpClient()
    http.document = Mock(
        return_value=(
            b'<a href="/login/logout.php">out</a><script>{"userid":42}</script>',
            ORIGIN + "/my/",
        )
    )
    assert import_session(http, path).user_id == "42"
    assert http.session.cookies.get("MoodleSession") == "session-secret"
    http.document = Mock(return_value=(b'<input name="logintoken">', ORIGIN + "/login/index.php"))
    with pytest.raises(FadError):
        import_session(http, path)
    assert not http.session.cookies
    http.close()


# Verifica la conversione dei parametri annidati nel formato delle API Moodle.
def test_nested_moodle_parameters():
    assert flatten({"ids": [1, 2], "plugindata": {"files_filemanager": 123}}) == {
        "ids[0]": 1,
        "ids[1]": 2,
        "plugindata[files_filemanager]": 123,
    }
