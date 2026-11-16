# Estensioni 0.3.0

Richiede Python 3.11.5+. Il minimo è stato alzato rispetto alla 0.2.0 per adottare
Pillow 13 e SoupSieve 4, versioni correttive segnalate dall'audit delle dipendenze.

Nella GUI aprire **Estensioni**. Le operazioni lente usano il worker dell'applicazione.
La CLI continua a funzionare senza Tk o display. I comandi seguenti si eseguono dopo
l'installazione del pacchetto; `python -m fad_downloader` equivale a `fad-downloader`.

## Download paralleli e ripresa

```bash
fad-downloader download --workspace ./raccolta --workers 3 --resume-files --keep-versions
```

Da 1 a 8 worker; predefinito 3 in GUI/CLI. Ogni worker ha una sessione HTTP distinta;
cookie iniziali copiati, annullamento, budget byte e intervallo richieste condivisi.
Manifest, storico SQLite e report sono aggiornati dal solo coordinatore. Il lock
workspace resta acquisito fino alla chiusura di tutti i worker.

La ripresa usa Range e If-Range solo con ETag forte e hash del parziale verificato.
Una risposta 200 riparte integralmente; 206 richiede intervallo ed ETag coerenti;
416 provoca un solo riavvio integrale. Senza un validatore affidabile si ricomincia
da zero. Nessun file incompleto viene pubblicato come definitivo. Stato e parziali
sono sotto `.fad/partials/`, vincolati all'account e alla risorsa. Il parziale completo
viene rimosso dopo la pubblicazione. I byte già presenti non consumano nuovamente il
budget di rete. `--no-resume-files` usa il trasferimento integrale precedente.

`--resume` conserva il significato precedente: recupero del piano di attività sospese.
È distinto da `--resume-files`, che riguarda i byte di un singolo file.

## Versioni dei materiali

```bash
fad-downloader versions --workspace ./raccolta --resource-id ID_RISORSA
fad-downloader version-restore --workspace ./raccolta --resource-id ID_RISORSA --number 1
```

Lo storico conserva file, HTML e asset in `.fad/objects/`, deduplicati per SHA256,
con indici in `.fad/versions/`. Non applica una scadenza o una cancellazione automatica:
lo spazio disponibile sul disco rimane il limite pratico. Lo storico parte dai file
presenti al momento dell'attivazione; versioni remote mai scaricate non sono ricostruite.
`--no-keep-versions` disabilita la conservazione delle nuove versioni.

Il ripristino è offline e crea una copia sotto `Versioni_ripristinate/`, preservando
i percorsi relativi degli asset. Non sovrascrive materiali modificati dall'utente e
non cambia il manifest corrente. Come ogni materiale locale, lo storico è accessibile
all'account del sistema operativo che possiede i file; non è un archivio cifrato.

## Pianificazione

```bash
fad-downloader schedule-add --workspace ./raccolta --at 2026-11-20T18:00:00+01:00 --interval 86400
fad-downloader schedule-list --workspace ./raccolta
fad-downloader --db-user NOME_UTENTE schedule-run --workspace ./raccolta --watch
fad-downloader schedule-cancel --workspace ./raccolta --job-id ID_JOB
```

Le date devono includere un fuso; la persistenza è UTC. Intervallo 0 = una volta.
I job non contengono password, cookie, token o comandi shell. Il runner dedicato
avvia una CLI download in un processo figlio senza shell. La password DB per questo
runner si fornisce nell'ambiente `FAD_DB_PASSWORD`; il login FAD continua a leggere
il `.env`. `--database`, `--db-user` e `--env-file` precedono `schedule-run`.
Non inserire password nella riga di comando. Un login mancante produce stato `blocked`.

Nella GUI usare **Pianificazione → Esegui automaticamente i job mentre l'app è aperta**.
Vengono usate le sessioni FAD e DB correnti. L'opzione va riabilitata dopo un riavvio;
la coda dei job persiste. Un job non tiene accesi il computer o l'applicazione.
Per esecuzione dopo logout serve mantenere attivo il runner mediante il gestore di
servizi del sistema scelto; questa versione non installa servizi globali.

Un lock impedisce due runner concorrenti. I job interrotti da crash rimangono
`running`, senza retry alla cieca: verificarne il report, disattivarli e crearne uno
nuovo. Errori e autenticazione bloccata non generano ripetizioni automatiche.
Un job ricorrente riuscito programma la prossima esecuzione rispetto all'ora del run.

## SSO e MFA

```bash
fad-downloader sso-login
fad-downloader scan --workspace ./raccolta --session-file ./secrets/session.json
```

L'autenticazione viene completata nel browser del sistema, inclusi i passaggi del
provider SSO e MFA. Da quel browser esportare **solo la sessione Moodle** nel formato:

```json
[{"name":"MoodleSession","value":"VALORE_DA_BROWSER","domain":"fad.its-ictpiemonte.it","secure":true}]
```

Importazione disponibile anche nella scheda **Moodle / SSO**. Il cookie deve essere
del dominio FAD e viene verificato mediante `/my/` e ID utente remoto prima dell'uso.
Cookie di provider esterni non sono accettati. Il programma non raccoglie password
del provider e non automatizza MFA. Il cookie resta in memoria; il JSON selezionato
rimane sotto il controllo dell'utente: proteggerlo, rimuoverlo dopo l'importazione,
non versionarlo. Su Linux è richiesto `chmod 600` anche per questo file.
Una sessione scaduta richiede una nuova importazione.

Il flusso è assistito dal browser: non installa estensioni né importa automaticamente
il profilo del browser. Provider che vincolano la sessione al browser/dispositivo
possono impedire il riuso. Non è una garanzia di supporto per ogni SSO esistente.

## API Moodle e upload

Su richiesta dell?utente ? stata rimossa la possibilit? di inserire un token API
Moodle, sia nella GUI sia nella CLI. Non sono disponibili i comandi `api-info`,
`api-call` e `upload`, n? i controlli per adapter plugin e upload dei compiti.
Il login FAD normale e la sessione browser SSO restano disponibili.

## Aggiornamenti e rollback

```bash
fad-downloader update-check
fad-downloader update-install
fad-downloader update-auto --enabled yes
fad-launch
fad-downloader update-rollback
```

Fonte predefinita: `edoardoquerio-pixel/final-exams-python`, rilevata da Git.
`--repository proprietario/repository` cambia la fonte. Sono supportate release pubbliche
stabili `vX.Y.Z`, con asset `fad_downloader-X.Y.Z-py3-none-any.whl` e `digest` SHA256
nell'API GitHub. Non vengono pubblicate release o fatti push dall'updater.
Se il repository non contiene una release compatibile il controllo lo segnala.

Il download usa una sessione separata da Moodle, HTTPS, host GitHub consentiti,
limiti di dimensione e tempo e confronto del digest prima di eseguire il pacchetto.
L'ambiente candidato riceve una copia delle sole dipendenze runtime già installate,
con chiusura transitiva e vincoli di versione verificati. Non eredita i pacchetti di
sviluppo estranei all'app. `pip check`, import dalla directory candidata
e avvio CLI devono riuscire prima di cambiare il puntatore attivo. Dipendenze nuove o
incompatibili richiedono aggiornamento esplicito dell'installazione di base: non vengono
scaricate automaticamente da indici aggiuntivi. Il candidato è autonomo rispetto alle
librerie della base; la base rimane necessaria al launcher e al rollback iniziale.

`fad-launch` applica al riavvio l'ambiente verificato. Con gli aggiornamenti automatici
abilitati controlla la release a ogni avvio; il comando storico `fad-downloader` continua
a lanciare l'installazione da cui è stato eseguito. Il rollback riattiva l'ambiente
precedente (o la base al primo aggiornamento) e disabilita l'automatismo, per evitare
di reinstallare subito la versione appena annullata. Gli ambienti precedenti restano
disponibili; questa versione non li cancella automaticamente.
