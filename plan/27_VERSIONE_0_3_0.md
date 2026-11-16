# Versione 0.3.0 — 16 novembre 2026

> Modifica successiva dell'utente: rimosso l'inserimento token API da GUI e CLI,
> con i controlli dipendenti di upload e adapter. Le descrizioni di tali funzioni
> in questo verbale conservano lo storico della prima implementazione.
> Rimossa successivamente anche l'intera pianificazione (GUI, CLI e runner).

## Esito

Implementate le estensioni richieste, confrontate nel [piano 26](26_ESTENSIONI_IMPLEMENTAZIONE.md).
Disponibili nella GUI tramite **Estensioni** e nella CLI; [guida completa](../app/EXTENSIONS.md).
Commit locali per modifiche coerenti, come autorizzato dall'utente. Nessun push,
pubblicazione, upload reale, consegna finale o tentativo quiz eseguito.

La 0.3.0 è un candidato locale verificato: la messa in esercizio e il collaudo reale
delle nuove integrazioni restano distinti dall'implementazione e dai test automatici.

## Funzioni e scelte verificate

| Funzione | Implementazione | Controlli principali |
|---|---|---|
| Download paralleli | 1–8 worker, sessioni HTTP isolate, contesto autenticato congelato per run | Concorrenza effettiva, byte/frequenza condivisi, nessun cookie di altro account propagato, commit coordinati |
| Ripresa file | Range/If-Range con ETag forte e hash del parziale | Interruzione/restart, 200, 206 invalido, ETag cambiato, 416 e rimozione parziale completo |
| Versioni | Oggetti SHA256 deduplicati, indici per risorsa, nessuna scadenza automatica | Recupero contenuto originale e asset, oggetto corrotto rifiutato, nessuna sovrascrittura del corrente |
| Scheduler | Job persistenti UTC, runner GUI/CLI, processi senza shell | Scadenze, ricorrenze, blocchi autenticazione, lock concorrenti e stato incerto dopo crash |
| Aggiornamenti | GitHub Releases, digest, venv candidato autonomo, launcher e rollback | Digest errato, installazione fallita, rollback alla base, dipendenze transitive e installazione reale Windows/Linux |
| Upload compiti | API ufficiali separate dal downloader, selezione per nome in GUI | Capability, plugin file, editabilità, limiti, modifiche dopo anteprima, ricevuta e consenso; finalizzazione distinta |
| SSO/MFA | Login nel browser e importazione esplicita di MoodleSession | Dominio/HTTPS, permessi file Linux, identità remota e pulizia sessione rifiutata |
| Plugin | Capability discovery e adapter API di lettura registrati esplicitamente | Funzioni non abilitate rifiutate, scritture compiti riservate al flusso dedicato |

## Verifiche finali

| Ambiente/prova | Esito |
|---|---|
| Windows Python 3.14.7, sorgenti | 177 passati, 5 saltati |
| Windows, wheel installata in ambiente candidato | 177 passati, 5 saltati |
| Ubuntu WSL Python 3.14.4, wheel installata, Xvfb e temporanei POSIX | 182 passati, nessuno saltato |
| Wheel confrontata byte per byte con tutti i moduli sorgenti | Identica |
| Smoke su candidati Windows e Linux | Due utenti, download, integrità, storico e PDF personali riusciti |
| Ruff, Bandit e pip check Windows | Superati |
| pip check candidati autonomi Windows/Linux | Superati |
| Build wheel/sdist | Superata; guida inclusa nello sdist, nessun `.env` reale o DB nei pacchetti |
| Audit online delle 23 dipendenze runtime Linux corrette | Nessuna vulnerabilità nota rilevata |
| Installazione Linux completamente offline da lock con SHA256, pip check e smoke | Superata |

Gli skip Windows sono quattro test GUI per display assente e uno specifico Linux.
Gli stessi test sono inclusi nella suite Linux passata con Xvfb.

Il primo candidato Linux ereditava un conflitto fra librerie di sviluppo non richieste
dall'app. L'updater è stato corretto per copiare solo la chiusura runtime necessaria:
non sono state modificate le librerie dell'interprete WSL preesistente. Le dipendenze
di test sono state aggiunte ai candidati soltanto dopo pip check e smoke del runtime.

L'audit iniziale ha segnalato 45 voci (incluse ripetizioni/alias) su certifi, Pillow
e SoupSieve. Aggiornati certifi 2026.10.18, Pillow 13.0.0 e SoupSieve 4.0; ripetuto
l'audit con risultato pulito. Il minimo della 0.3.0 è **Python 3.11.5**, richiesto dalle
librerie corrette; i precedenti risultati 3.10 valgono per la 0.2.0.
Gli script della matrice aggiuntiva ora prevedono 3.11 aggiornato e 3.12; tale matrice
non è stata ripetuta per la 0.3.0 e non viene conteggiata come superata.

## Artefatti

In `app/.verification-artifacts/`, ignorata da Git:

- wheel e sdist 0.3.0;
- freeze runtime e lock SHA256 delle 23 dipendenze;
- wheelhouse Linux x86_64 / CPython 3.14;
- manifest SHA256 dei pacchetti e del lock;
- audit iniziale e corretto (`audit-runtime-030*.json`);
- candidati di installazione e script locali di verifica.

Pipeline Windows finale: `app/.verification-windows-030-release.log`.
Le evidenze private FAD precedenti rimangono separate e non sono state incorporate.
La guida Windows usa l'ambiente locale `app/.venv-verifica`, aggiornato per la 0.3.0;
gli interpreti precedenti esterni al progetto sono stati preservati.

## Prerequisiti e limiti residui

- Upload: richiede un servizio REST Moodle con token personale, funzioni e uploadfiles
  abilitati. Le prove sono simulate; nessun compito reale è stato inviato.
- Il salvataggio sostituisce l'insieme dei file della consegna e, per alcuni compiti,
  costituisce già consegna. La GUI espone questo effetto prima del consenso.
- SSO: flusso assistito dal browser con importazione della sessione, non integrazione
  automatica con ogni provider. Il provider reale non è stato collaudato oggi.
- Plugin: interrogazione API dichiarativa; renderer offline per un plugin sconosciuto
  richiede un adapter dedicato. Non è supporto universale a ogni plugin Moodle.
- Updater: richiede una release pubblica compatibile nel repository configurato.
  Nessuna release è stata pubblicata; trasferimento e controlli GitHub testati con fixture.
- Lo scheduler funziona con app/runner attivo; non installa servizi globali né accende
  il computer. Le credenziali non vengono salvate nei job.
- Restano il collaudo manuale su desktop Linux autonomo e le prove non esaustive su
  DNS bloccante/crash del piano precedente. Il nuovo censimento visivo completo FAD
  e l'hash di ogni file remoto non sono stati ripetuti.

Questi limiti non vengono trasformati in successi. Prima dell'uso in produzione,
verificare le integrazioni sul sito effettivo e registrare i risultati nel presente gate.
