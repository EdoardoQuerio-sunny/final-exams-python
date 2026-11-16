# Estensioni del prodotto — 16 novembre 2026

Richiesta: implementare le funzionalità prima rimandate, confrontando le alternative.
Autorizzati commit locali per ogni modifica coerente; nessun push richiesto.
Le prove automatiche non inviano consegne reali o pubblicano release.

## Alternative e decisioni

| Funzione | Alternative considerate | Scelta e controllo principale |
|---|---|---|
| Download concorrenti | Sessione HTTP condivisa; processi; thread con sessioni isolate | Thread limitati e sessioni clonate; coordinatore unico per manifest/SQLite, limite byte condiviso, percorsi univoci |
| Ripresa file | Ripartenza integrale; Range senza validatore; Range con ETag forte | Range/If-Range con ETag forte, stato parziale verificato, fallback 200 integrale; mai concatenare rappresentazioni diverse |
| Versioni | Copie complete; BLOB SQLite soltanto; oggetti indirizzati da SHA256 | Oggetti immutabili deduplicati e indici per risorsa nel workspace, nessuna scadenza automatica, ripristino esplicito |
| Scheduler | Cron/Utilità pianificazione specifici OS; servizio esterno; runner persistente portabile | Coda locale con scadenze UTC e runner CLI/GUI; lock, nessuna shell arbitraria, esecuzione non sovrapposta e credenziali richieste al momento dell'esecuzione |
| Aggiornamenti | pip non vincolato; sovrascrittura del programma attivo; release verificata in venv separato | GitHub Releases del repository configurato, wheel con SHA256, ambiente separato e switch al riavvio; nessuna esecuzione del pacchetto prima della verifica |
| Upload | Automazione fragile dei form; API REST ufficiali | upload.php e mod_assign_save_submission; distinguere salvataggio e consegna finale, capability discovery, conferma specifica e nessun retry automatico delle scritture |
| SSO/MFA | Raccolta password IdP; automazione di ogni provider; browser più sessione/token Moodle | Browser per autenticazione; import sessione Moodle verificata o token API, provider delegato al browser, nessun aggiramento MFA |
| Plugin Moodle | Allargare liberamente route; importare codice arbitrario; adapter espliciti | Registro di adapter selezionati e funzioni API dichiarate dal server, route restrittive conservate, funzione non disponibile segnalata |

Il supporto a ogni SSO/plugin esistente non è verificabile universalmente. Il contratto
è un'integrazione estendibile con capability discovery ed errori espliciti; la FAD reale
deve abilitare il servizio ufficiale e concedere le funzioni richieste all'utente.

## Sequenza e accettazione

1. Motore trasferimenti: parallelismo, ripresa e versioni; regressioni per errori di
   rete, ETag cambiato, byte range invalido, conflitti, account e contenuti recuperati.
2. API Moodle: autenticazione token/sessione, SSO browser, upload e adapter; verificare
   account, capability, file locali, errori remoti e separazione salvataggio/consegna.
3. Pianificazione: persistenza e runner con processi senza shell, esiti e blocchi
   autenticazione visibili; nessuna credenziale nel job.
4. Aggiornamenti: repository già presente `edoardoquerio-pixel/final-exams-python`,
   selezione release, digest, ambiente separato, rollback; test senza GitHub reale.
5. GUI/CLI e documentazione: tutte le funzioni raggiungibili, messaggi e limiti chiari.
6. Suite completa Windows e Linux/Xvfb, Ruff, Bandit, pip check, build e smoke.

## Fonti tecniche

- HTTP Range/If-Range: https://www.rfc-editor.org/rfc/rfc9110.html
- Moodle file API: https://docs.moodle.org/dev/Web_services_files_handling
- Moodle funzioni: https://docs.moodle.org/dev/Web_service_API_functions
- Installazioni pip: https://pip.pypa.io/en/stable/topics/secure-installs/

## Avanzamento

Implementazione completata nella 0.3.0, con commit locali separati per piano, motore,
API/SSO/upload, scheduler, updater, interfacce e correzioni emerse dai controlli.
Risultati e limiti nel [registro 27](27_VERSIONE_0_3_0.md).

Il controllo dell'updater ha portato a scegliere un venv autonomo che copia solo la
chiusura transitiva delle dipendenze runtime già installate, verificandone i vincoli:
ereditare tutto l'ambiente di sviluppo importava conflitti estranei all'app.
Il contesto di autenticazione dei worker è congelato all'inizio del run, per evitare
che una riautenticazione trasferisca un account diverso ai task successivi.

L'audit online ha richiesto aggiornamenti di certifi, Pillow e SoupSieve. Le versioni
corrette impongono Python 3.11.5+: il minimo e gli script della matrice sono stati
aggiornati esplicitamente; nessuna compatibilità 3.10 è promessa per la 0.3.0.
Le prove automatiche Linux comprendono 182 test; Windows 177 e 5 skip espliciti.
