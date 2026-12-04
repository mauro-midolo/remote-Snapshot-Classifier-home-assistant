<p align="center">
  <img src="custom_components/remote_snapshot_classifier/brand/icon.png" width="96" alt="Icona di Remote Snapshot Classifier">
</p>

# Remote Snapshot Classifier per Home Assistant

[![Validate](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/validate.yml/badge.svg)](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/validate.yml)
[![Tests](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/tests.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)

🇬🇧 [Read in English](README.md)

La versione remota di
[Snapshot Classifier](https://github.com/mauro-midolo/snapshot-classifier-home-assistant):
invece di un modello addestrato da te ed eseguito in locale, lo snapshot di una
telecamera di Home Assistant viene analizzato da un modello di visione ospitato da
NVIDIA, di default
[Nemotron 3 Nano Omni](https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning).
**Nessun addestramento**: descrivi le situazioni a parole, oppure fai semplicemente
una domanda.

Due tipi di classificazione, scelti alla configurazione e modificabili dopo:

- **Classi fisse**: elenchi tu gli stati possibili, con una descrizione facoltativa
  (*"La mia auto: Fiat Panda grigia con barre sul tetto"*, *"Altra auto"*,
  *"Vuoto"*) e il modello ne sceglie uno, con una probabilità per ogni classe.
- **Risposta libera**: fai una domanda (*"Quale auto è parcheggiata? Rispondi con
  colore, marca e modello"*) e la risposta del modello diventa lo stato
  (*"Fiat Panda grigia"*, *"Tesla Model 3 bianca"*, …).

> ⚠️ Le immagini vengono inviate ai server NVIDIA (o all'API che configuri). Non
> usarlo su telecamere le cui immagini devono restare in casa.

## Funzionalità

- Configurazione interamente da interfaccia: telecamera, API key, classi fisse o
  domanda libera. Tutto è modificabile dopo dalle opzioni, compreso il tipo di
  classificazione.
- Entità per ogni classificatore: **Stato**, **Confidenza**, **Occupato**,
  **&lt;classe&gt; presente** (classi fisse), pulsante **Analizza ora** ed evento
  **Risultato incerto**. Il modello spiega anche la sua scelta (attributo `reason`).
- Analizza un nuovo snapshot quando cambia un attributo della telecamera (es.
  `timestamp` delle telecamere ring-mqtt), a intervallo fisso o solo su richiesta.
  Le immagini identiche non vengono mai inviate due volte.
- Ritaglio facoltativo, così il modello guarda solo la parte di immagine che conta.
- Salvataggio facoltativo degli snapshot incerti in una cartella.
- Azione `remote_snapshot_classifier.analyze` per analizzare la telecamera o
  un'immagine su disco e ottenere il risultato (comoda per mettere a punto classi e
  domanda).
- Ragionamento on/off, modello, indirizzo dell'API e dimensione dell'immagine nelle
  opzioni avanzate: funziona qualsiasi API chat completions compatibile OpenAI con
  input di immagini.
- Nessun pacchetto Python aggiuntivo: funziona su ogni installazione di Home
  Assistant.

## Installazione

### HACS (consigliata)

1. HACS → ⋮ → **Repository personalizzati** → aggiungi
   `https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant`, tipo
   **Integrazione**.
2. Cerca **Remote Snapshot Classifier** in HACS e scaricalo.
3. Riavvia Home Assistant.

### Manuale

Copia `custom_components/remote_snapshot_classifier` nella cartella
`custom_components` della configurazione di Home Assistant e riavvia.

## 1. Ottieni una API key NVIDIA

1. Apri <https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning>
   ed effettua l'accesso (basta un account sviluppatore NVIDIA gratuito).
2. Clicca **Get API Key** → **Generate Key** e copiala (inizia con `nvapi-`).

Il piano gratuito ha limiti di frequenza (richieste al minuto): analizza a ogni
nuovo snapshot o ogni qualche minuto, non ogni pochi secondi.

## 2. Aggiungi l'integrazione

**Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Remote Snapshot
Classifier**:

1. **Nome** (es. `Parcheggio`), **Telecamera**, **API key NVIDIA** e **Tipo di
   classificazione**. La chiave viene verificata con una piccola richiesta.
2. Con le **classi fisse**: una classe per riga, eventualmente seguita da `:` e da
   una descrizione che aiuta il modello a riconoscerla:

   ```text
   La mia auto: Fiat Panda grigia con barre sul tetto, targa che finisce con 12
   Altra auto: qualsiasi altro veicolo
   Vuoto: nessun veicolo nel posto auto
   ```

   I nomi (prima dei `:`) diventano gli stati del sensore *Stato*. Il **Contesto**
   facoltativo descrive la scena (*"Il posto auto è quello a sinistra, delimitato
   da strisce gialle"*). Poi scegli, entrambe facoltative:
   - *Classe che significa "vuoto"* → crea il sensore **Occupato**.
   - *Classe da seguire* (es. `La mia auto`) → crea il sensore **La mia auto
     presente**.
3. Con la **risposta libera**: scrivi la **Domanda** (e un **Contesto**
   facoltativo). Chiedi una risposta breve e coerente, es. *"Quale auto è
   parcheggiata nel posto? Rispondi con colore, marca e modello, oppure 'nessuna'
   se il posto è libero."*

Se la telecamera ha l'attributo `timestamp` il classificatore analizza ogni nuovo
snapshot, altrimenti controlla ogni 5 minuti. Si cambia dalle opzioni.

## Opzioni

**Impostazioni → Dispositivi e servizi → Remote Snapshot Classifier → Configura**
apre un menu:

- **Domanda e contesto** (risposta libera) o **Classi e contesto** (classi fisse):
  cambia in qualsiasi momento cosa viene chiesto al modello.
- **Impostazioni generali**: le opzioni qui sotto, compreso il tipo di
  classificazione (cambiandolo ti vengono chieste la domanda o le classi).
- **Modello e API key**: le opzioni *Modello e API* qui sotto.

| Opzione | Predefinito | Descrizione |
| --- | --- | --- |
| Tipo di classificazione | scelto alla configurazione | *Classi fisse* o *Risposta libera*. Cambiandolo vengono chieste le classi o la domanda. |
| Telecamera | scelta alla configurazione | La telecamera da analizzare. |
| Soglia di confidenza | 70 % | Classi fisse: sotto questa confidenza lo *Stato* è `uncertain` (Incerto). In entrambi i casi sotto la soglia scatta l'evento *Risultato incerto*. In modalità libera lo *Stato* mostra sempre la risposta. |
| Quando analizzare | attributo se esiste `timestamp`, altrimenti intervallo | *Quando cambia l'attributo della telecamera*, *A intervallo fisso*, *Solo manualmente*. |
| Attributo della telecamera da osservare | `timestamp` | Attributo il cui cambiamento significa "nuovo snapshot". Non usare `entity_picture`/`access_token`: cambia ogni 5 minuti anche senza una nuova immagine. |
| Intervallo | 300 s | Intervallo di controllo. Le immagini identiche non vengono analizzate due volte. |
| Ritaglio | immagine intera | Sinistra (x), alto (y), larghezza, altezza in 0–1: viene inviata solo questa parte dell'immagine. |
| Cartella per gli snapshot incerti | – | es. `/media/remote_snapshot_classifier/uncertain`. Deve essere una cartella consentita (`/media` lo è di default). I file prendono il nome dalla risposta e dalla sua percentuale. |
| **Modello e API key** (voce del menu) | | |
| Nuova API key | – | Lascia vuoto per mantenere quella attuale. |
| Modello | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | Qualsiasi modello di visione dell'API. |
| Indirizzo dell'API | `https://integrate.api.nvidia.com/v1` | Qualsiasi API chat completions compatibile OpenAI (anche un NIM locale, vLLM, …). |
| Ragionamento | attivo | Il modello ragiona prima di rispondere: più preciso, più lento, più token. |
| Dimensione massima dell'immagine | 1024 px | Lato più lungo dell'immagine inviata. |

Le classi *vuoto* / *da seguire* si scelgono subito dopo le classi.

## Entità

Per un classificatore chiamato *Parcheggio*:

| Entità | Descrizione |
| --- | --- |
| `sensor.parcheggio_stato` | Fisse: classe migliore, oppure `uncertain` sotto la soglia. Libera: la risposta. Attributi: `best_class` / `answer`, `confidence`, `probabilities` (fisse, % per classe), `reason`, `uncertain`, `threshold`, `snapshot_time`, `analyzed_at`, `inference_seconds`, `model`. |
| `sensor.parcheggio_confidenza` | Confidenza della classe migliore / della risposta (%). |
| `binary_sensor.parcheggio_occupato` | Solo classi fisse: `on` quando la classe "vuoto" ha probabilità sotto il 50 %. |
| `binary_sensor.parcheggio_la_mia_auto_presente` | Solo classi fisse: `on` quando la classe seguita ha probabilità del 50 % o più. |
| `button.parcheggio_analizza_ora` | Analizza lo snapshot attuale (anche se invariato). |
| `event.parcheggio_risultato_incerto` | Scatta `uncertain` con gli stessi dati dello stato, più `image_path` se salvato. |

Esempio: notifica quale auto è parcheggiata (risposta libera).

```yaml
alias: Parcheggio - quale auto
triggers:
  - trigger: state
    entity_id: sensor.parcheggio_stato
    not_to: [unknown, unavailable]
actions:
  - action: notify.mobile_app_mio_telefono
    data:
      message: >
        Parcheggiata: {{ trigger.to_state.state }}
        ({{ state_attr('sensor.parcheggio_stato', 'reason') }})
```

## Azione `remote_snapshot_classifier.analyze`

Analizza subito la telecamera (le entità vengono aggiornate) o un'immagine su disco
(le entità non vengono toccate) e restituisce il risultato:

```yaml
action: remote_snapshot_classifier.analyze
data:
  config_entry_id: 0123456789abcdef
  image_path: /media/parcheggio/20261204_101500.jpg  # facoltativo
response_variable: result
```

Utile da *Strumenti per sviluppatori → Azioni* per provare classi e domande su
immagini salvate.

## Come funziona

- Immagine dalla telecamera (`camera.async_get_image`) → ritaglio → lato più lungo
  ridotto alla dimensione massima → JPEG → inviata con il prompt all'API chat
  completions (`/chat/completions`, immagine come `image_url` base64).
- Il prompt elenca le classi con le descrizioni (o la domanda) e chiede una
  risposta JSON con le probabilità (o risposta e confidenza) e una breve
  motivazione, nella lingua di Home Assistant. Il ragionamento del modello si
  attiva con `chat_template_kwargs.enable_thinking` e `/think` / `/no_think`.
- La risposta viene interpretata in modo tollerante (blocchi di ragionamento,
  blocchi di codice, maiuscole diverse); le probabilità sono normalizzate al 100 %.
- Se il modello finisce i token mentre ragiona (succede con immagini complesse,
  es. contare le persone), la stessa richiesta viene rifatta senza ragionamento.
- Una API key rifiutata (401/403) fa chiedere una nuova chiave (notifica
  *Riconfigura*). Troppe richieste (429) e timeout rendono le entità non disponibili
  fino all'analisi successiva.

Le probabilità sono la stima del modello stesso, non calibrate come quelle di un
classificatore addestrato: regola la soglia guardando qualche giorno di risultati.

## Risoluzione dei problemi

- **Sempre incerto / classe sbagliata**: aggiungi dettagli alle descrizioni delle
  classi e al contesto, usa il ritaglio, attiva il ragionamento.
- **Risposte libere che cambiano formulazione** (*"Panda grigia"*, *"Fiat Panda,
  grigia"*): chiedi un formato preciso nella domanda, oppure passa alle classi
  fisse.
- **Non disponibile con "429"**: hai raggiunto il limite di richieste; analizza meno
  spesso.
- **"L'API key è stata rifiutata" salvando le opzioni**: il browser può riempire
  il campo *Nuova API key* con la password di Home Assistant; svuotalo.
- **Modello non trovato**: controlla il nome del modello su build.nvidia.com (*View
  code* lo mostra) e l'indirizzo dell'API.
- Log di debug (includono le risposte grezze del modello):

  ```yaml
  logger:
    logs:
      custom_components.remote_snapshot_classifier: debug
  ```

## Sviluppo

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest
```

## Licenza

[MIT](LICENSE). NVIDIA, Nemotron e build.nvidia.com sono marchi di NVIDIA; questo
progetto non è affiliato né approvato da NVIDIA. L'uso dell'API NVIDIA è soggetto
ai termini di NVIDIA.
