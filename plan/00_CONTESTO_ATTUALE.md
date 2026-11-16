# Contesto corrente - 16 novembre 2026

## Ultima modifica: materiale di test raccolto in test/

Suite in `test/tests/`, script in `test/scripts/`, log/cache/pacchetti e dati privati
di collaudo in `test/artifacts/`, esempi in `test/examples/`, anteprime in `test/previews/`.
Guida: [test/README.md](../test/README.md). La configurazione pytest è nella root.
Le vecchie directory app/.verification-* e app/.test-tmp-* sono state spostate;
i loro contenuti storici sono preservati senza riscriverne i riferimenti interni.
Il database demo è ora `test/artifacts/data/demo.sqlite3`; quello reale resta in `data/`.
L'ambiente di avvio Windows rimane in app/.venv-verifica per preservare l'avvio dall'IDE.
Ultimo collaudo: Linux/Xvfb 187 passati; Windows 182 passati e 5 skip, build/smoke riusciti.

## Ultima modifica: database nella directory del progetto

Il percorso predefinito è ora `data/archive.sqlite3` nella root di questo progetto;
il demo usa `data/demo.sqlite3`. Entrambi sono stati spostati da AppData con backup
SQLite, verifica di integrità, identità e conteggi, quindi rimozione delle origini.
Conservati utente, credenziali protette, storico e BLOB. Cartella `data/` privata ed
esclusa da Git. `--database` prevale; `FAD_DATABASE_DIR` permette una directory alternativa.
I test isolano anche questo percorso, senza usare il database reale del progetto.

## Ultima modifica: rimozione pianificazione

Rimossi scheda Pianificazione, comandi CLI `schedule-*`, timer del runner GUI e modulo
scheduler, su richiesta dell'utente. Nessun job viene più avviato dall'applicazione.
Gli eventuali file di coda già presenti nei workspace sono preservati e non utilizzati.
I riferimenti alla pianificazione nei verbali precedenti descrivono lo storico.

## Ultima modifica richiesta: rimozione inserimento API Moodle

Rimosso l'inserimento manuale del token API Moodle dalla GUI e dalla CLI, con i
controlli dipendenti di upload e adapter e i comandi `api-info`, `api-call`, `upload`.
Il login FAD normale e il flusso browser SSO rimangono disponibili. Le descrizioni
delle API e degli upload nella prima implementazione 0.3.0 sotto riportata sono storiche.

## Estensioni 0.3.0 — stato corrente

L'utente ha richiesto di implementare tutte le funzionalità rimandate e autorizzato
commit locali per modifiche coerenti. Piano comparativo e scelte nel [registro 26](26_ESTENSIONI_IMPLEMENTAZIONE.md);
risultati e gate nel [registro 27](27_VERSIONE_0_3_0.md). Guida: [EXTENSIONS.md](../app/EXTENSIONS.md).

Implementati: download paralleli, ripresa HTTP con ETag forte, versioni locali,
pianificazione UTC, updater GitHub con ambiente candidato e rollback, import sessione
browser SSO, API Moodle con adapter dichiarativi e upload compiti con conferma.
Le indicazioni «upload rimandato» nelle sezioni storiche seguenti sono superate.
SSO/plugin non significa compatibilità universale: servizi abilitati e adapter specifici
restano prerequisiti, come descritto nella guida. Nessun upload reale o push effettuato.

Minimo 0.3.0: Python 3.11.5+ per le dipendenze corrette dopo audit. Suite della wheel:
Linux/Xvfb 182 passati; Windows 177 passati, 5 skip. Audit delle 23 dipendenze runtime
senza vulnerabilità note dopo correzione. Non riutilizzare i vecchi conteggi come attuali.

## Storico: controllo di stato precedente alla richiesta delle estensioni

## Stato operativo e gate corrente

Riferimento: [25_STATO_E_GATE_2026_11_16.md](25_STATO_E_GATE_2026_11_16.md).
Base verificata: commit `10c3f79` dell'11 novembre, working tree inizialmente pulito.
Le modifiche descritte nei registri del 9 novembre sono ora incluse nel commit;
le indicazioni di modifiche locali non pubblicate in quei registri sono storiche.

Verifica offline del 16 novembre: Windows 145 passati, 4 saltati (tre test GUI
senza display e uno specifico Linux); Ubuntu WSL, Python 3.14.4, Xvfb e directory
temporanea POSIX: 149 passati, nessuno saltato. Ruff, Bandit e pip check Windows
superati. Nessun nuovo collaudo FAD, audit online o build eseguito oggi.

Il vecchio blocco per 16 materiali non chiariti è superato dai registri 22 e 23.
Il rilascio finale resta da chiudere: desktop Linux autonomo, prove residue su
DNS/crash e dichiarazione del perimetro di completezza. I 22 quiz non revisionabili
sono limiti osservati dell'accesso FAD; un redirect esterno rimane rifiutato.
Upload rimandato. Nessuna messa in produzione o pubblicazione eseguita.

Le sezioni seguenti conservano i risultati alle rispettive date; i conteggi del
9 novembre precedono l'esclusione dei corsi non disponibili e il controllo quiz.

## Revisione del codice con le dispense Python Primi Passi

I rimandi ai due volumi sono raccolti nel [piano di architettura](02_ARCHITETTURA.md).
Rivisti il budget di rete e il retry, la verifica della copia locale su HTTP 304
e le transazioni SQLite con registrazione concorrente. Quattro casi di regressione.

Verifiche offline: Ubuntu con Xvfb 149 passati, Windows 148 passati e un test
specifico Linux saltato. Ruff, Bandit e pip check superati. Wheel installata in
un ambiente temporaneo e verificata con lo smoke test demo. Le rilevazioni FAD
reali riportate di seguito risalgono al controllo precedente.

## Contesto e controlli FAD del 9 novembre 2026

**Ultimo controllo:** [24_CONTROLLO_QUIZ_2026_11_09.md](24_CONTROLLO_QUIZ_2026_11_09.md).
Letti i 47 quiz: 25 con revisione riconosciuta, 22 senza (6 completati ma revisione
non permessa, 6 riservati per condizioni sul profilo, 10 senza cronologia consultabile).
Uno dei precedenti 23 ora è revisionabile ed è stato esportato: 5 file, 0 problemi.
Nessuna revisione accessibile ignorata rilevata, nessun tentativo avviato/inviato;
nessuna modifica al parser o regola automatica di esclusione aggiunta per questi quiz.

**Ultima decisione utente:** [23_IGNORA_CORSI_NON_DISPONIBILI.md](23_IGNORA_CORSI_NON_DISPONIBILI.md).
I riferimenti che restituiscono l'avviso di corso non disponibile vengono ora ignorati
senza avvisi di scansione. Verifica reale mirata: 15 ignorati, HTML valido conservato,
redirect esterno ancora segnalato. Nessuna blacklist permanente; gli altri errori restano
visibili. Per aggiornare la raccolta occorre riavviare l'app ed eseguire una nuova scansione.

**Fonte corrente:** [22_CHECK_COMPLETO_2026_11_09.md](22_CHECK_COMPLETO_2026_11_09.md).
Il progetto è il submodule `final-exams-python`, main, base a6939f4, recuperato dal
repository. Le modifiche di questo controllo sono locali e non pubblicate.

- Linux 3.10.22/3.12.16/3.14.4 e wheel installata: 143 test passati per prova;
  Windows 3.14.7: 139 passati, 4 saltati. Ruff/Bandit/pip check superati.
- Audit online di 22 dipendenze runtime Linux senza vulnerabilità note segnalate.
- Corretti script .sh CRLF dopo checkout Windows: `.gitattributes` impone LF.
- Aggiunto export passivo degli HTML da pluginfile e riconoscimento dell'avviso
  di corso non disponibile; tre regressioni, pacchetti ricostruiti e verificati.
- FAD attuale: 32 corsi, 282 sezioni, 657 risorse (526 file, 48 compiti, 28 URL,
  28 googlemeet, 24 review quiz, 3 pagine). Quattro campioni scaricati, incrementale,
  integrità/BLOB/PDF verificati; HTML reale sanificato con testo preservato.
- I vecchi 16 materiali sono chiariti: 15 riferimenti a corsi che la FAD dichiara
  non disponibili agli studenti; 1 HTML ora gestito. Non prova cancellazione sul server.
- Restano 39 avvisi classificati: 15 indisponibilità, 23 quiz senza review riconosciuta,
  1 redirect esterno rifiutato. Zero allegati non riconosciuti.
- I 147 riferimenti browser di ottobre sono ancora presenti, ma non è stato ripetuto
  un censimento visivo integrale né l'hash di ogni file remoto al 9 novembre.
- Evidenze correnti: `app/.verification-check-20261109/`, dati privati ignorati da Git.
  Nessun upload, consegna, nuovo tentativo o ampliamento dei permessi eseguito.

## Storico del 26 ottobre: non usare i gate e i conteggi seguenti come stato corrente

Leggere questo documento per riprendere il progetto esistente.
**Stato corrente:** [21_CORREZIONE_COMPLETEZZA.md](21_CORREZIONE_COMPLETEZZA.md).
Corrette tutte le omissioni accertate nel registro 20: 147 riferimenti del browser
ora presenti, 76 file prima mancanti scaricati e archiviati; due pagine aggiornate.
Nuovo catalogo: 642 risorse / 516 file. GUI aggiornata aperta e due casi verificati
visivamente. Linux 3.10/3.12/3.14: 140 passati ciascuno; Windows: 136 + 4 skip.
Restano i 37 avvisi precedenti e il relativo gate di completezza, distinti dai casi
del registro 20 appena risolti. I paragrafi seguenti conservano lo storico.
**Aggiornamento più recente:** [20_CONFRONTO_SITO_GUI.md](20_CONFRONTO_SITO_GUI.md).
Browser autenticato: aperte 279 sezioni dei 32 corsi. Trovati 33 riferimenti a materiali
didattici assenti dal catalogo corrente della GUI: 23 link con time e 10 allegati dei
compiti Python. Assenti anche 40 file consegnati e 3 feedback. Nessuna correzione
runtime ancora applicata; il precedente confronto hash non certificava completezza.
Evidenze finali e gate: [18_COLLAUDO_PRODUZIONE.md](18_COLLAUDO_PRODUZIONE.md).
Ultima verifica: [19_INTEGRITA_FAD.md](19_INTEGRITA_FAD.md): 438 file identici alla FAD
con nuovi GET e SHA256, 23 quiz identici; una pagina locale da aggiornare (100 caratteri
aggiunti nella versione remota). Tutti i 458 BLOB riletti senza errori.
I documenti 12–17 conservano lo storico; i loro problemi superati non sono lo stato corrente.

## Stato e decisioni dell'utente

- Lavorare esclusivamente in 10_Programmazione_Python/Final exams project/, codice in app/.
- Continuare FAD Downloader 0.2.0; non ricominciare da zero.
- Destinazione produzione: Linux. **Gate NO-GO:** restano 16 materiali non riconosciuti.
- Upload compiti rimandato. Nessun admin fra gli utenti DB.
- L'utente ha autorizzato il collaudo in sola lettura di tutti i corsi FAD accessibili.
  Scansione, download e seconda passata sono stati eseguiti; non ripeterli senza un motivo nuovo.
- Nessun upload, consegna, nuovo tentativo quiz, push o pubblicazione eseguito.
- Le credenziali FAD sono lette internamente dal .env: non stamparle o leggerne i valori nei prompt.
  Non riportare HTML privato, nomi dei corsi, materiali, voti o risposte.
- R03 e le regole comuni sono riallineati alla scelta .env già registrata nel documento 13:
  niente keyring nel login corrente, salvataggio dopo successo, GUI mascherata e cancellazione esplicita.
  Il file non è cifrato; i riferimenti keyring nel piano iniziale sono storici.

## Verifiche concluse

- Linux con Xvfb e filesystem POSIX: 129 test passati su ciascuna versione
  Python 3.10.22, 3.12.15 e 3.14.4, nessuno saltato.
- Wheel installata in virtualenv Linux pulito e offline: suite completa superata.
- Windows Python 3.14.7: 125 passati, 4 saltati (Tk assente e test POSIX).
- Ruff, Bandit, pip check e audit online del runtime Linux senza segnalazioni.
- Build wheel/sdist e lock SHA256 di 22 dipendenze runtime Linux verificati.
  Wheelhouse offline specifico per Linux x86_64 / CPython 3.14.
- Benchmark sintetico: 1.000 risorse GUI, 10.000 record nel manifest;
  i comandi UI misurati rientrano nei 200 ms. Misure e limiti nel registro 18.
- Il precedente fallimento permessi 0600 sul mount Windows è superato nella prova POSIX.
  Non significa che il mount Windows offra gli stessi permessi.
- La GUI Windows non trova init.tcl nell'installazione Python globale; GUI Linux verificata con Xvfb.

## Collaudo FAD reale

32 corsi, 279 sezioni, 564 risorse rilevate.
438 file, 23 review quiz completati e 2 pagine sono stati verificati attraverso
la prima prova e il ritest della correzione. Le 101 altre attività sono link, googlemeet e consegne.

Prima passata: 462 scaricate, 1 pagina non supportata.
Seconda: 438 invariate, 24 export aggiornati, stessa pagina esclusa.
Verifica del primo workspace: 463 file, 0 problemi. SQLite integro.
926 operazioni nello storico; PDF di 50 pagine aperto; hash di un BLOB campione verificato.

La pagina aveva una generalbox senza no-overflow: corretto exporter.py con fallback
limitato alla pagina Moodle, più due test per contenuto, sanitizzazione ed esclusione navigazione.
Ritest reale di entrambe le pagine: 2 scaricate, 0 problemi, testo visibile preservato.
Il ritest usa un workspace/DB separato: il vecchio report non è stato riscritto come successo.

## Problemi ancora aperti

- 16 avvisi materiali: 15 risposte HTML del modulo resource con notifica e senza file
  riconosciuto; 1 file HTML diretto da pluginfile. Non dichiararli vuoti, inesistenti o risolti.
- 1 collegamento verso un host diverso rifiutato dalla policy: non allargare il confine
  di fiducia per far sparire l'avviso. Nessuna credenziale inviata all'host esterno.
- 20 quiz senza tentativi completati/revisionabili riconosciuti: non crearne o inviarne di nuovi.
- DNS bloccante, crash e carico non sono coperti in modo esaustivo; nessun desktop
  Linux autonomo provato. Nessun libro disponibile nel catalogo reale di questa prova.
- Non dichiarare tutti i criteri di accettazione chiusi solo perché la suite è verde.

## Mappa e strumenti

- app/README.md: avvio, credenziali, utenti, GUI/CLI e installazione candidata.
- app/src/fad_downloader/: gui/cli; domain/services; moodle/network/exporter;
  storage/state; database/pdf_reports; env_config/credentials/observability.
- app/tests/: test sintetici; conftest isola configurazione e blocca rete esterna.
- app/check_windows.ps1: pipeline Windows che si ferma agli errori.
- app/check_production_linux.sh: mount POSIX temporaneo sotto il progetto, test come
  utente ordinario, installazione pulita e opzionalmente matrice --compat.
  In questo workspace usa in lettura l'interprete preesistente ~/fad-v001-venv.
- app/prepare_linux_lock.py: wheelhouse, lock con hash e manifest di integrità.
- app/smoke_release.py, stress_acceptance.py: prove offline sintetiche.
- app/live_acceptance.py e live_scan_diagnostics.py: comandi reali espliciti;
  non includerli nella suite automatica.
- app/.verification-artifacts/: log, pacchetti, freeze, audit, hash e misure; ignorati da Git.
- app/.verification-live/: dati FAD privati e DB di collaudo; ignorati da Git.
  Gli utenti di questi DB hanno password casuali non conservate: non sono account di produzione.
- Non eseguire i vecchi check_linux.sh/check_release.sh senza leggerli: scrivono sotto HOME.
- Nessuna modifica agli esercizi. La cartella non tracciata degli esercizi sul modulo OS
  è esterna al progetto finale e va lasciata intatta.

## Ripresa operativa

Controllare Git status e preservare il diff. Leggere il registro 18 e i contratti pertinenti.
Prossimo lavoro: chiarire i 16 materiali con evidenza strutturale o confronto browser,
definire la gestione sicura del file HTML come materiale e aggiungere regressioni.
Non cambiare requisiti o segnare avvisi come successi per rendere verde il rilascio.
Dopo nuove modifiche eseguire i controlli pertinenti e aggiornare il gate.
