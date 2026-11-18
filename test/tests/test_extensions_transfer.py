# Importa le librerie e i componenti necessari al modulo.
from dataclasses import replace
from threading import Barrier, Event, Lock

import pytest

from fad_downloader.demo import DEMO_ACCOUNT, DemoHttp, catalog
from fad_downloader.domain import FadError, Limits, Naming, identifier
from fad_downloader.services import Downloader, plan, verify
from fad_downloader.storage import SafeRoot
from fad_downloader.versions import list_versions, restore_version


# Simula il componente necessario alla prova con dati controllati.
class Response:
    # Prepara i dati della risposta o del client simulato usato nella prova.
    def __init__(self, url, status, headers, chunks):
        self.url, self.status_code, self.headers, self.data = url, status, headers, chunks

    # Rende la risposta di prova utilizzabile nel blocco with.
    def __enter__(self):
        return self

    # Conclude la risposta di prova lasciando propagare gli errori.
    def __exit__(self, *args):
        pass


# Simula il componente necessario alla prova con dati controllati.
class ResumeHttp:
    # Prepara i dati della risposta o del client simulato usato nella prova.
    def __init__(self):
        self.cancel = Event()
        self.limits = Limits()
        self.requests = []
        self.responses = []

    # Simula la risposta HTTP necessaria alla verifica.
    def request(self, url, **kwargs):
        self.requests.append(kwargs["headers"])
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    # Fornisce i blocchi della risposta usata nella prova.
    def chunks(self, response):
        for item in response.data:
            if isinstance(item, Exception):
                raise item
            yield item


# Verifica la ripresa di un trasferimento interrotto attraverso una richiesta Range.
def test_range_resume_after_interruption(tmp_path):
    resource = replace(catalog().resources[0], size=6)
    tasks = plan([resource], tmp_path, DEMO_ACCOUNT, Naming())
    http = ResumeHttp()
    http.responses = [
        Response(
            resource.url,
            200,
            {"ETag": '"v1"', "Content-Length": "6"},
            [b"abc", FadError("NETWORK", "Interrotto")],
        ),
        Response(
            resource.url,
            206,
            {"ETag": '"v1"', "Content-Length": "3", "Content-Range": "bytes 3-5/6"},
            [b"def"],
        ),
    ]
    downloader = Downloader(http, DEMO_ACCOUNT, resume_files=True)
    assert downloader.run(tasks, tmp_path)["counts"] == {"fallito": 1}
    assert not (tmp_path / tasks[0].relative).exists()
    assert downloader.run(tasks, tmp_path)["counts"] == {"scaricato": 1}
    assert http.requests[1]["Range"] == "bytes=3-"
    assert http.requests[1]["If-Range"] == '"v1"'
    assert (tmp_path / tasks[0].relative).read_bytes() == b"abcdef"
    assert verify(tmp_path)["issues"] == []


# Controlla che due versioni diverse di un file non siano unite durante la ripresa.
@pytest.mark.parametrize(
    "status,etag,range_value,expected",
    [
        (200, '"v2"', None, b"uvwxyz"),
        (206, '"v2"', "bytes 3-5/6", None),
        (206, '"v1"', "bytes 2-5/6", None),
    ],
)
def test_changed_representation_never_concatenated(tmp_path, status, etag, range_value, expected):
    r = replace(catalog().resources[0], size=6)
    tasks = plan([r], tmp_path, DEMO_ACCOUNT, Naming())
    http = ResumeHttp()
    headers = {"ETag": etag, "Content-Length": "6" if status == 200 else "3"}
    if range_value:
        headers["Content-Range"] = range_value
    http.responses = [
        Response(r.url, 200, {"ETag": '"v1"'}, [b"abc", FadError("NETWORK", "Interrotto")]),
        Response(r.url, status, headers, [expected or b"def"]),
    ]
    downloader = Downloader(http, DEMO_ACCOUNT, resume_files=True)
    downloader.run(tasks, tmp_path)
    result = downloader.run(tasks, tmp_path)
    if expected:
        assert (tmp_path / tasks[0].relative).read_bytes() == expected
    else:
        assert result["counts"] == {"fallito": 1}
        assert not (tmp_path / tasks[0].relative).exists()


# Prova il ripristino della versione precedente insieme agli allegati.
def test_version_history_restores_original_and_assets(tmp_path):
    tasks = plan(catalog().resources, tmp_path, DEMO_ACCOUNT, Naming())
    downloader = Downloader(DemoHttp(), DEMO_ACCOUNT, keep_versions=True)
    downloader.run(tasks, tmp_path)
    for task in tasks:
        versions = list_versions(tmp_path, task.resource.id)
        assert len(versions) == 1
        restored = restore_version(tmp_path, DEMO_ACCOUNT, task.resource.id, 1)
        source = tmp_path / versions[0]["record"]["path"]
        assert (tmp_path / restored["paths"][0]).read_bytes() == source.read_bytes()


# Verifica client separati e conteggio condiviso dei byte nei download paralleli.
def test_parallel_uses_isolated_clients_and_shared_budget(tmp_path):
    # La barriera sincronizza i due download per provare una vera sovrapposizione.
    # Il lock protegge i contatori letti e modificati dai due thread della prova.
    barrier, mutex = Barrier(2), Lock()
    active, peak = [0], [0]

    # Simula il componente necessario alla prova con dati controllati.
    class ParallelHttp(DemoHttp):
        limits = Limits(run_bytes=5)

        # Crea una sessione di prova distinta per controllare il lavoro parallelo.
        def clone(self):
            return ParallelHttp(self.cancel)

        # Fornisce i blocchi della risposta usata nella prova.
        def chunks(self, response, limit=None):
            with mutex:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            barrier.wait(timeout=5)
            try:
                yield b"abc"
            finally:
                with mutex:
                    active[0] -= 1

    base = catalog().resources[0]
    resources = [replace(base, id=identifier(str(i)), size=3) for i in range(2)]
    tasks = plan(resources, tmp_path, DEMO_ACCOUNT, Naming())

    # La dimensione dichiarata deve corrispondere ai dati simulati dalla risposta.
    ParallelHttp.request = lambda self, url, **kw: Response(url, 200, {"Content-Length": "3"}, [])
    report = Downloader(ParallelHttp(), DEMO_ACCOUNT, workers=2).run(tasks, tmp_path)
    assert peak[0] == 2
    assert report["counts"] == {"scaricato": 1, "fallito": 1}
    assert verify(tmp_path)["issues"] == []


# Controlla che una versione danneggiata sia rifiutata prima del ripristino.
def test_version_object_corruption_cannot_restore(tmp_path):
    tasks = plan(catalog().resources[:1], tmp_path, DEMO_ACCOUNT, Naming())
    Downloader(DemoHttp(), DEMO_ACCOUNT, keep_versions=True).run(tasks, tmp_path)
    entry = list_versions(tmp_path, tasks[0].resource.id)[0]
    SafeRoot(tmp_path).write(entry["record"]["object"], [b"corrotto"])
    with pytest.raises(FadError, match="corrotto"):
        restore_version(tmp_path, DEMO_ACCOUNT, tasks[0].resource.id, 1)


# Verifica quali dati sono condivisi tra le sessioni HTTP dei thread.
def test_parallel_http_sessions_share_only_throttle_and_cancel():
    from fad_downloader.network import HttpClient

    parent = HttpClient()
    parent.session.cookies.set("MoodleSession", "synthetic", domain="fad.its-ictpiemonte.it")
    child = parent.clone()
    assert child.session is not parent.session
    assert child.cancel is parent.cancel
    assert child._throttle is parent._throttle
    child.close()
    assert parent.session.cookies.get("MoodleSession") == "synthetic"
    parent.close()


# Controlla che un intervallo non accettato riavvii il download senza unire dati incompatibili.
def test_unsatisfiable_range_restarts_without_concatenation(tmp_path):
    r = replace(catalog().resources[0], size=3)
    tasks = plan([r], tmp_path, DEMO_ACCOUNT, Naming())
    http = ResumeHttp()
    http.responses = [
        Response(r.url, 200, {"ETag": '"v1"'}, [b"abc", FadError("NETWORK", "Interrotto")]),
        FadError("RANGE_NOT_SATISFIABLE", "HTTP 416"),
        Response(r.url, 200, {"ETag": '"v2"', "Content-Length": "3"}, [b"xyz"]),
    ]
    downloader = Downloader(http, DEMO_ACCOUNT, resume_files=True)
    downloader.run(tasks, tmp_path)
    assert downloader.run(tasks, tmp_path)["counts"] == {"scaricato": 1}
    assert "Range" in http.requests[1] and "Range" not in http.requests[2]
    assert (tmp_path / tasks[0].relative).read_bytes() == b"xyz"
    assert not list((tmp_path / ".fad/partials").glob("*.bin"))


# Verifica che lo storico conservi entrambe le versioni di una risorsa.
def test_versions_preserve_both_representations(tmp_path):
    r = replace(catalog().resources[0], size=3)
    tasks = plan([r], tmp_path, DEMO_ACCOUNT, Naming())
    http = ResumeHttp()
    http.responses = [
        Response(r.url, 200, {"ETag": '"v1"'}, [b"abc"]),
        Response(r.url, 200, {"ETag": '"v2"'}, [b"xyz"]),
    ]
    downloader = Downloader(http, DEMO_ACCOUNT, resume_files=True, keep_versions=True)
    downloader.run(tasks, tmp_path)
    downloader.run(tasks, tmp_path)
    assert len(list_versions(tmp_path, r.id)) == 2
    restored = restore_version(tmp_path, DEMO_ACCOUNT, r.id, 1)
    assert (tmp_path / restored["paths"][0]).read_bytes() == b"abc"
    assert (tmp_path / tasks[0].relative).read_bytes() == b"xyz"


# Controlla che una nuova autenticazione non trasferisca cookie estranei ai lavori già preparati.
def test_parallel_reauthentication_cannot_spread_another_accounts_cookies(tmp_path):
    from fad_downloader.domain import Account, ORIGIN

    # Simula il componente necessario alla prova con dati controllati.
    class SessionHttp(DemoHttp):
        # Prepara i dati della risposta o del client simulato usato nella prova.
        def __init__(self, principal=b"OLD", cancel=None):
            super().__init__(cancel)
            self.principal = principal

        # Crea una sessione di prova distinta per controllare il lavoro parallelo.
        def clone(self):
            return SessionHttp(self.principal, self.cancel)

        # Simula la risposta HTTP necessaria alla verifica.
        def request(self, url, **kwargs):
            if url.endswith("first"):
                raise FadError("AUTH_REQUIRED", "Sessione scaduta")
            return Response(url, 200, {"Content-Length": "3"}, [self.principal])

        # Fornisce i blocchi della risposta usata nella prova.
        def chunks(self, response, limit=None):
            yield from response.data

    http = SessionHttp()
    base = catalog().resources[0]
    resources = [
        replace(
            base,
            id=identifier(str(i)),
            size=3,
            url=ORIGIN + "/pluginfile.php/1/" + ("first" if i == 0 else str(i)),
        )
        for i in range(5)
    ]
    tasks = plan(resources, tmp_path, DEMO_ACCOUNT, Naming())

    # Cambia i cookie del coordinatore per verificare l'isolamento dei thread già preparati.
    def change_account():
        http.principal = b"NEW"
        return Account(ORIGIN, "different-account")

    report = Downloader(http, DEMO_ACCOUNT, reauthenticate=change_account, workers=2).run(
        tasks, tmp_path
    )
    assert report["partial"]
    for task in tasks[1:]:
        assert (tmp_path / task.relative).read_bytes() == b"OLD"
