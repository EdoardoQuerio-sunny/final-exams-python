# FAD Downloader 0.3.0

Applicazione Python per GNU/Linux con GUI italiana e CLI condivisa. Raccoglie materiali e test già svolti della FAD in una directory consultabile offline.

La 0.3.0 richiede **Python 3.11.5 o successivo** per usare le versioni corrette delle
dipendenze grafiche e HTML. Il supporto Python 3.10 documentato nei vecchi collaudi
riguarda la precedente 0.2.0.

La versione 0.3.0 aggiunge download paralleli, ripresa HTTP dei file, versioni locali,
aggiornamenti da GitHub Releases e accesso browser SSO.
La GUI espone queste funzioni nel pulsante **Estensioni**. La [guida estensioni](EXTENSIONS.md)
descrive prerequisiti, comandi e limiti; il [piano comparativo](../plan/26_ESTENSIONI_IMPLEMENTAZIONE.md)
documenta le alternative scelte. Le nuove operazioni di scrittura sono provate con
servizi simulati: nessuna consegna reale è stata inviata durante lo sviluppo.

## Avvio nel repository su Windows

```powershell
& "./app/.venv-verifica/Scripts/python.exe" -m fad_downloader --demo
```

Rimuovere `--demo` per accedere alla FAD. `preview_gui.py` cattura una schermata e chiude automaticamente la finestra: non è il launcher.
Il comando parte dalla cartella principale del progetto. Per avviare dall'IDE aprire
`app/run.py` e selezionare `app/.venv-verifica/Scripts/python.exe`, con le dipendenze
0.3.0 installate. Gli ambienti precedenti esterni al progetto non sono stati aggiornati.

## Utenti DB, archivio BLOB e report PDF

Gli utenti del database sono distinti dall'account FAD. SQLite non ha account nativi:
la tabella `users` contiene gli utenti applicativi, tutti ordinari e con gli stessi permessi.
Non esiste un ruolo amministratore. Il login FAD e il suo `.env` mantengono il comportamento precedente.

Nella nuova barra superiore:

1. «Registra utente DB» crea un account (nome di 3-40 lettere/numeri/._-, password di almeno 8 caratteri).
2. «Accedi DB» seleziona l'utente proprietario dei download; «Esci DB» termina solo questa sessione.
3. Accedere alla FAD, scansionare, selezionare e scaricare come prima. Il download richiede un utente DB.
4. «Archivio BLOB» mostra soltanto lo storico dell'utente connesso. È possibile scegliere il file principale o un allegato e ripristinarlo dal DB in un nuovo percorso.
5. «Report PDF» genera con ReportLab il report personale: utente, data, corso, risorsa, esito, numero di file e byte. Il report può avere più pagine e non incorpora i contenuti dei BLOB.
6. «Importa workspace» archivia i file già registrati nei manifest delle versioni precedenti. Hash e dimensioni vengono verificati; file mancanti o modificati non vengono importati. L'importazione è attribuita all'utente DB connesso e non ricostruisce le date storiche originali.

La registrazione non crea utenti sulla FAD.

L'accesso DB usa una finestra unica con nome utente e password.
In caso di errore la finestra resta aperta e permette di correggere i dati; si chiude
solo dopo un accesso riuscito. «Crea un account DB» apre la registrazione.

Le password degli utenti DB sono conservate
con hash scrypt e salt casuale, non nel `.env`. Le sessioni DB scadono dopo 8 ore.
Ogni query di storico, ripristino e report verifica la sessione e filtra per proprietario.
Un workspace usato per scaricare/importare viene associato al database e all'utente DB;
per un altro utente scegliere una directory diversa. Al cambio utente la GUI propone `~/FAD/utenti/ID`.

Ogni file scaricato, compresi gli allegati degli export HTML, viene copiato in SQLite.
`objects` registra hash e dimensione; `object_chunks.data` contiene il contenuto **BLOB**
in blocchi da 1 MiB. Questo evita un singolo BLOB enorme e mantiene la memoria limitata.
La transazione comprende l'intera risorsa e i suoi allegati. I contenuti identici sono deduplicati
per utente; lo storico conserva ogni operazione. Se l'archiviazione fallisce, i file locali restano
conservati, il report indica `archiviazione_fallita` e il task resta ritentabile.

Database reale: `data/archive.sqlite3` nella directory principale del progetto,
sia su Windows sia su Linux. Il database demo è `data/demo.sqlite3`.
Da un pacchetto installato, la cartella `data` è relativa alla directory di avvio.
`FAD_DATABASE_DIR` permette di scegliere una directory diversa; `data/` è esclusa da Git.
`--database /percorso/archive.sqlite3` sceglie un file alternativo. SQLite è incluso in Python (`sqlite3`),
quindi non richiede un server. La dipendenza PDF è `reportlab`.

La separazione degli utenti è applicativa: il file SQLite contiene i dati di tutti gli utenti DB
e non è cifrato. Chi ha accesso diretto al file con lo stesso account del sistema operativo può leggerlo.
Il backup dello stato del workspace non include SQLite: chiudere tutte le istanze dell'applicazione
prima di copiare anche il file DB, oppure usare strumenti che gestiscono correttamente SQLite/WAL.

### Due utenti dimostrativi

`--demo` usa un database separato `demo.sqlite3` e crea due utenti ordinari:

| Utente DB | Password solo demo |
|---|---|
| studente1 | DemoStudente1! |
| studente2 | DemoStudente2! |

La GUI demo apre `studente1`; usare «Accedi DB» per provare `studente2` e verificare la separazione.
Il database reale non viene popolato con account o password predefiniti.
La modalità demo non consente il login FAD reale né l'importazione di workspace reali nel DB dimostrativo.
`create_demo_archive.py` crea un esempio offline sotto `demo-database/`, con due utenti,
download BLOB e un [report PDF dimostrativo](examples/report_download_studente1.pdf).
I PDF non sovrascrivono file esistenti: scegliere una nuova destinazione.

```bash
fad-downloader user-add primo_utente
fad-downloader user-add secondo_utente
fad-downloader --db-user primo_utente download --workspace "$HOME/FAD/utente1"
fad-downloader --db-user primo_utente db-history
fad-downloader --db-user primo_utente report-pdf --output report_utente1.pdf
fad-downloader --db-user primo_utente db-import --workspace "$HOME/FAD/utente1"
fad-downloader --db-user primo_utente restore-blob --object-id 1 --output recuperato.bin
fad-downloader --db-user studente2 download --demo --workspace "$HOME/FAD-demo/utente2"
```

La password DB viene richiesta senza eco; non passarla come argomento. Per i download reali
il login DB è interattivo: `--non-interactive` non è utilizzabile insieme all'archiviazione obbligatoria.
`plan` e `--dry-run` continuano a funzionare senza creare utenti, DB o BLOB.

## Installazione Ubuntu

Aprire il terminale nella cartella `app`:

```bash
sudo apt update
sudo apt install python3-venv python3-tk gnome-keyring
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
fad-downloader --demo
```

La GUI richiede un desktop; la CLI funziona senza display. Il login usa il file `.env` e non richiede un portachiavi. Python minimo dichiarato 3.10; collaudo locale con Python 3.14.

## Credenziali

Compilare `app/.env`:

```dotenv
FAD_USERNAME='nomeutente'
FAD_PASSWORD='password'
```

Nell'installazione di sviluppo il file viene cercato accanto a `pyproject.toml`; nel pacchetto installato nella directory corrente. `--env-file /percorso/.env`, prima del sottocomando, sceglie un file esplicito. Lo stesso file viene usato sia per lettura sia per salvataggio. Le variabili d'ambiente `FAD_USERNAME`/`FAD_PASSWORD` e il portachiavi non vengono usati dal login; nessuna interpolazione `${...}`.

All'avvio la GUI carica username e password dal `.env`, con password mascherata. I campi possono essere modificati; dopo un accesso riuscito le credenziali usate vengono salvate automaticamente nello stesso file e riproposte al prossimo avvio. Un login rifiutato non sovrascrive le credenziali precedenti. «Carica .env» rilegge il file senza riavvio; «Dimentica password» svuota entrambe le chiavi nel file. La demo non modifica le credenziali salvate. Il salvataggio è atomico, conserva commenti e altre impostazioni e non registra i valori nei log. Se il salvataggio fallisce, l'accesso resta valido e un messaggio segnala che le credenziali non sono state conservate.

`.env` contiene la password in chiaro ed è ignorato da Git. Su Linux usare `chmod 600 .env`. Password, cookie e sesskey non vengono inseriti in cataloghi, piani o report. Non passare la password negli argomenti del comando.

## Interfaccia e flusso completo

1. Accedere, poi premere «Scansiona FAD» per caricare i corsi accessibili. Leggere gli avvisi. Il login non avvia la scansione automaticamente.
2. Scegliere un workspace distinto per ogni account e per la demo.
3. Cercare e selezionare corsi, sezioni, materiali o singoli tentativi completati.
4. Configurare nomenclatura e associazioni corso/cartella.
5. Generare l'anteprima, controllare le destinazioni e scaricare.
6. Consultare il report, verificare i file e aprire l'indice raggruppato per corso.

«Scansiona FAD» aggiorna il catalogo salvato: nuovi contenuti e metadati aggiornati sono evidenziati. Risorse non più rilevate sono segnalate senza cancellare file; uno scan parziale non prova una rimozione. Catalogo, report e indice salvati sono apribili senza login.
Link e consegne non supportati restano visibili come attività del catalogo: il downloader
li segnala come non supportati e non visita tali URL. La validazione dei metadati non
amplia la policy delle richieste HTTP.

Per il tema Snap, la scansione carica anche le sezioni disponibili nel menu che non
sono presenti nell'HTML iniziale. Usa esclusivamente il frammento di lettura
`theme_snap/section`, senza eseguire JavaScript. Le sezioni vengono conservate nel catalogo,
anche quando sono vuote o non contengono file scaricabili. Sezioni omonime rimangono distinte.
Con il filtro «Tutti» sono visibili anche corsi e sezioni senza risorse; i filtri materiali/test
mostrano soltanto i gruppi corrispondenti. Se un frammento non è accessibile, la sezione
resta visibile come «Non disponibile» e la scansione lo segnala.
Rieseguire «Scansiona FAD» per aggiornare i cataloghi creati prima di questa correzione.

Modelli: `{course_id}`, `{course_name}`, `{section_index}`, `{section_name}`, `{activity_id}`, `{activity_name}`, `{quiz_id}`, `{attempt_id}`. Ogni modello produce un solo nome; le associazioni possono contenere sottocartelle. Gli allegati preservano i percorsi dichiarati dalle API o ricavati da `mod_folder`. Percorsi già assegnati prevalgono sulle nuove regole, senza rinomine implicite.

«Salva impostazioni» conserva nomenclatura e mapping nel workspace; directory, default e limiti nella configurazione globale. All'avvio le impostazioni workspace prevalgono su quelle globali. Linux: `$XDG_CONFIG_HOME/fad-downloader/settings.json`, oppure `~/.config/fad-downloader/settings.json`; Windows: `%APPDATA%/fad-downloader/settings.json`.

## Interruzioni e conflitti

«Annulla» conserva i file completati. Un file interrotto riparte da zero; niente HTTP Range. Il piano viene salvato prima del download; fallimenti e conflitti restano recuperabili. «Ritenta falliti» prepara una nuova anteprima; dopo un riavvio accedere allo stesso account e usare «Recupera piano».

È prevista una sola riautenticazione automatica per download tramite `.env`, verificando l'identità dell'account. Senza credenziali disponibili è necessario un nuovo accesso manuale.

File modificati localmente non vengono sovrascritti. «Copia conflitti» prepara destinazioni alternative e conserva la copia modificata. Gli export HTML usano generazioni: un errore conserva la precedente versione; le generazioni obsolete non vengono eliminate automaticamente.

## Backup e recupero

«Backup stato» conserva manifest, catalogo, impostazioni, piano e report in `.fad/backups`. Non include gli allegati: per proteggerli copiare l'intero workspace.

«Ripristina backup» conserva lo stato corrente, applica un backup interno e ricrea l'indice. Può recuperare un manifest JSON corrotto; rifiuta schemi futuri e account diversi riconoscibili. Lo schema 1 della 0.0.1 resta compatibile con valori predefiniti per i nuovi campi. Nessuna conversione implicita di schemi sconosciuti.

L'inventario riconosce temporanei `.part-*`; la rimozione resta manuale. Non modificare lo stato mentre l'app sta lavorando.

## CLI

`scan` e `plan` mostrano gli ID degli oggetti nel campo `tasks[].id`.
Usare `--course-id ID` per scegliere un corso e `--resource-id ID_OGGETTO` per scegliere
un oggetto; entrambe le opzioni sono ripetibili. La selezione rispetta anche `--type`:
un ID assente dai corsi o dal tipo selezionati produce un errore.
`--resource-id` non è combinabile con `--resume` o `--copy-conflicts`, che recuperano
piani precedenti. La scansione conserva comunque il catalogo completo.

```bash
fad-downloader plan --demo --course-id 1
fad-downloader plan --demo --course-id 1 --resource-id ID_OGGETTO
fad-downloader download --demo --course-id 1 --resource-id ID_OGGETTO --workspace ./demo-workspace
```

Sostituire `ID_OGGETTO` con un ID mostrato dall'anteprima.

```bash
fad-downloader --help
fad-downloader scan --demo --workspace "$HOME/FAD-demo"
fad-downloader plan --demo --workspace "$HOME/FAD-demo"
fad-downloader download --demo --workspace "$HOME/FAD-demo"
fad-downloader verify --workspace "$HOME/FAD-demo"
fad-downloader catalog --workspace "$HOME/FAD-demo"
fad-downloader report --workspace "$HOME/FAD-demo"
fad-downloader backup --workspace "$HOME/FAD-demo"
fad-downloader recovery --workspace "$HOME/FAD-demo"
fad-downloader restore --workspace "$HOME/FAD-demo" --backup .fad/backups/NOME_BACKUP
fad-downloader --env-file .env --db-user primo_utente download --course-id 123 --type materials
fad-downloader --db-user primo_utente download --resume
fad-downloader --db-user primo_utente download --copy-conflicts
```

`plan` e `download --dry-run` non scrivono materiali o stato; una scansione reale richiede comunque rete. `scan` salva il catalogo. `--type`: all/materials/quizzes. `--workspace` prevale sulla directory globale; default `~/FAD` o `~/FAD-demo`. `--file-limit` e `--run-limit`, prima del sottocomando, regolano i byte per la CLI. In GUI usare «Limiti».

Codici: 0 riuscito, 1 errore, 2 configurazione, 3 esito parziale/problemi di verifica, 4 autenticazione richiesta, 130 interruzione da tastiera.

## Sicurezza, limiti e ambito

Origine HTTPS fissa, TLS verificato, redirect controllati, DNS privato rifiutato. Endpoint di lettura consentiti; login e logout espliciti. Nessun avvio/invio di quiz o consegne. HTML senza script, form attivi, campi nascosti e caricamenti remoti. Tipi di domanda non riconosciuti sono rifiutati; risposte, voti e feedback non visibili non vengono ricostruiti.

Gli allegati originali non vengono eseguiti e restano file non attendibili. Materiali e risultati non sono cifrati: proteggere il workspace con i permessi del proprio account.

Limiti iniziali: documenti 20 MiB, file 2 GiB, totale 10 GiB, 10.000 pagine/risorse; timeout 10 s, budget richiesta 300 s. Configurabili entro massimi validati. Richieste seriali, intervallo 250 ms, massimo 3 tentativi GET. Retry-After oltre 30 s viene segnalato per ritentare successivamente.

L'annullamento è cooperativo; DNS bloccato può ritardare la chiusura. Le protezioni filesystem presuppongono un workspace non modificabile da utenti ostili.

SSO/MFA, SCORM, forum, video esterni, script dinamici, PDF dei test e HTTP Range sono fuori dall'ambito concordato. La replica delle sottocartelle richiede percorsi esposti da Moodle. Non si garantisce compatibilità con ogni tema o plugin.

## Log e diagnostica

I log su file sono attivi per default a livello `INFO`. Il terminale mostra il percorso;
la GUI offre «Apri log». Per una diagnosi dettagliata avviare:

```powershell
& "./app/.venv-verifica/Scripts/python.exe" -m fad_downloader --log-level DEBUG
```

Oppure, su Linux: `fad-downloader --log-level DEBUG`.
`--log-dir /percorso/logs` sceglie una directory; `--no-log` disabilita la scrittura.
Queste opzioni precedono il sottocomando, per esempio `fad-downloader --log-level DEBUG download --demo`.

Directory predefinita: `%LOCALAPPDATA%/fad-downloader/logs` su Windows;
`$XDG_STATE_HOME/fad-downloader/logs` o `~/.local/state/fad-downloader/logs` su Linux.
Formato JSON Lines: una riga per evento, con ora UTC, livello, PID, thread, sessione
e identificativo dell'operazione. Ogni processo usa un proprio file per evitare
collisioni nella rotazione: massimo 5 MiB e 5 copie precedenti per processo.
I file di processi precedenti restano disponibili e possono essere archiviati o rimossi manualmente.

Copertura: avvio/uscita, GUI e worker, login/logout, disponibilità `.env`, portachiavi,
richieste e redirect, retry, scansione, pianificazione, download/export, byte trasferiti,
scritture atomiche e lock, configurazione, catalogo, piani, backup/ripristino e integrità.
`DEBUG` aggiunge dettagli di rete e filesystem; `INFO` registra esiti e tempi;
`WARNING`/`ERROR` evidenziano i problemi. Gli errori includono codice, tipo e nomi funzione/righe.

Password, username, cookie, token, valori delle query, payload, HTML, titoli dei corsi,
nomi dei materiali e percorsi di lavoro non vengono registrati. Le risorse sono identificate
da un prefisso dell'hash; la rete usa solo nomi di route conosciute e nomi di parametri consentiti.
I messaggi grezzi delle eccezioni e i log delle librerie HTTP non vengono copiati nei file.
Su Linux i nuovi file hanno permessi `600`. I log diagnostici possono essere prodotti anche
in simulazione, che continua a non scrivere materiali o stato del workspace.

## Test e build

La scansione include ora anche gli allegati introduttivi dei compiti, le consegne
già presenti e i PDF di feedback, conservando il collegamento al compito. Queste sono
operazioni di lettura. Su richiesta dell'utente sono stati rimossi l'inserimento del
token API Moodle e i flussi dipendenti di upload e adapter API. I link file con parametro `time` numerico
sono riconosciuti. Dopo l'aggiornamento riavviare l'app e premere «Scansiona FAD» per
aggiornare anche i cataloghi salvati prima della correzione.

Il [confronto diretto con la FAD](../plan/19_INTEGRITA_FAD.md) documenta dimensioni,
SHA256, export e BLOB. `python verify_fad_integrity.py` ripete la prova reale sul più
recente collaudo in `.verification-live/`, senza sovrascriverne i download; può trasferire
diversi GB. `--exports-only` ricontrolla soltanto gli HTML usando il catalogo salvato.
Legge internamente `.env`: eseguirlo solo nell'ambito di un collaudo reale autorizzato.
I test sintetici del verificatore non contattano la rete.

Per il gate di produzione Linux consultare [lo stato corrente del rilascio](../plan/25_STATO_E_GATE_2026_11_16.md).
Il candidato locale non è una dichiarazione di completezza del Moodle reale.
Il bundle offline generato in `.verification-artifacts/` è specifico per Linux x86_64,
CPython 3.14; contiene dipendenze bloccate con hash. A gate chiuso, dalla cartella `app`:

```bash
(cd .verification-artifacts && sha256sum -c SHA256SUMS)
python3 -m venv .venv-produzione-linux
.venv-produzione-linux/bin/python -m pip install --no-index --require-hashes --find-links .verification-artifacts/wheelhouse-linux -r .verification-artifacts/requirements-production-linux.lock
.venv-produzione-linux/bin/python -m pip install --no-index --no-deps .verification-artifacts/fad_downloader-0.3.0-py3-none-any.whl
.venv-produzione-linux/bin/fad-downloader --env-file .env
```

Usare un filesystem Linux con permessi POSIX per credenziali e dati di produzione.
Gli account DB ordinari si registrano dall'app; i DB sotto `.verification-live/` sono
solo archivi di collaudo con utenze temporanee, separati dall'archivio di produzione.

Ambiente Windows dedicato: `.venv-verifica/` (non versionato). Dopo averlo creato
con `python -m venv .venv-verifica`, installare con il suo interprete
`-m pip install -e '.[dev]' setuptools wheel`.
`powershell -ExecutionPolicy Bypass -File ./check_windows.ps1` ripete test, Ruff,
Bandit, controllo dipendenze, build e prova della wheel installata separatamente.
Gli esiti dei test saltati devono essere letti: un display mancante lascia aperti i test GUI.
`smoke_release.py` prova due utenti, download demo, integrità, storico e PDF
con dati temporanei nella sola directory `.verification-smoke/`.

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python -m ruff check src tests
python -m bandit -r src/fad_downloader
python -m build
```

Senza display Linux usare `xvfb-run -a python -m pytest -q`. I test bloccano rete e isolano configurazione globale. `check_linux.sh` e `check_release.sh` verificano Linux, build, installazione wheel, demo e dipendenze. `requirements-linux-tested.txt` registra versioni provate; non è un lock con hash.

Moduli: domain, storage, network, credentials, env_config, moodle, exporter, services, state, gui, cli, demo. Stato dei requisiti e del collaudo: [registro 0.1.0](../plan/13_VERSIONE_0_1_0.md).
