<p align="center">
  <img src="custom_components/remote_snapshot_classifier/brand/icon.png" width="96" alt="Remote Snapshot Classifier icon">
</p>

# Remote Snapshot Classifier for Home Assistant

[![Validate](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/validate.yml/badge.svg)](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/validate.yml)
[![Tests](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant/actions/workflows/tests.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)

🇮🇹 [Leggi in italiano](README.it.md)

The remote sibling of
[Snapshot Classifier](https://github.com/mauro-midolo/snapshot-classifier-home-assistant):
instead of a model you train yourself and run locally, the snapshot of a Home
Assistant camera is analyzed by a vision language model hosted by NVIDIA,
[Nemotron 3 Nano Omni](https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning)
by default. **No training**: you describe the situations in words, or you just ask
a question.

Two kinds of classification, chosen at setup and changeable later:

- **Fixed classes**: you list the possible states, with an optional description
  (*"My car: grey Fiat Panda with roof bars"*, *"Other car"*, *"Empty"*) and the
  model picks one, with a probability for every class.
- **Free answer**: you ask a question (*"Which car is parked? Answer with colour,
  make and model"*) and the answer of the model becomes the state
  (*"Grey Fiat Panda"*, *"White Tesla Model 3"*, …).

> ⚠️ The pictures are sent to NVIDIA's servers (or to the API you configure).
> Don't use it on cameras whose pictures must stay at home.

## Features

- Setup entirely from the UI: camera, API key, fixed classes or free question.
  Everything can be changed later from the options, including the kind of
  classification.
- Entities for each classifier: **Status**, **Confidence**, **Occupied**,
  **&lt;class&gt; present** (fixed classes), **Analyze now** button and an
  **Uncertain result** event. The model also explains its choice (`reason`
  attribute).
- Analyzes a new snapshot when a camera attribute changes (e.g. `timestamp` of
  ring-mqtt cameras), at a fixed interval, or only on demand. Identical images are
  never sent twice.
- Optional crop, so the model only looks at the part of the picture that matters.
- Optionally saves uncertain snapshots to a folder.
- `remote_snapshot_classifier.analyze` action to analyze the camera or a picture
  from disk and get the result back (handy to fine-tune classes and question).
- Reasoning on/off, model, API address and image size in the advanced options:
  any OpenAI-compatible chat completions API with image input works.
- No extra Python packages: it works on every Home Assistant installation.

## Installation

### HACS (recommended)

1. HACS → ⋮ → **Custom repositories** → add
   `https://github.com/mauro-midolo/remote-snapshot-classifier-home-assistant`, type
   **Integration**.
2. Search for **Remote Snapshot Classifier** in HACS and download it.
3. Restart Home Assistant.

### Manual

Copy `custom_components/remote_snapshot_classifier` into the `custom_components`
folder of your Home Assistant configuration and restart.

## 1. Get an NVIDIA API key

1. Open <https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning>
   and sign in (a free NVIDIA developer account is enough).
2. Click **Get API Key** → **Generate Key** and copy it (it starts with `nvapi-`).

The free tier has rate limits (requests per minute): analyze on new snapshots or
every few minutes, not every few seconds.

## 2. Add the integration

**Settings → Devices & services → Add integration → Remote Snapshot Classifier**:

1. **Name** (e.g. `Parking`), **Camera**, **NVIDIA API key** and **Kind of
   classification**. The key is checked with a tiny request.
2. With **fixed classes**: one class per line, optionally followed by `:` and a
   description that helps the model recognize it:

   ```text
   My car: grey Fiat Panda with roof bars, plate ending in 12
   Other car: any other vehicle
   Empty: no vehicle in the parking spot
   ```

   The names (before the `:`) become the states of the *Status* sensor. The
   optional **Context** describes the scene (*"The parking spot is the one on the
   left, marked with yellow lines"*). Then choose, both optional:
   - *Class meaning "empty"* → creates the **Occupied** sensor.
   - *Class to track* (e.g. `My car`) → creates the **My car present** sensor.
3. With **free answer**: write the **Question** (and an optional **Context**).
   Ask for a short, consistent answer, e.g. *"Which car is parked in the spot?
   Answer with colour, make and model, or 'none' if the spot is empty."*

If the camera has a `timestamp` attribute the classifier analyzes every new snapshot,
otherwise it polls every 5 minutes. Change it in the options.

## Options

**Settings → Devices & services → Remote Snapshot Classifier → Configure** opens a
menu:

- **Question and context** (free answer) or **Classes and context** (fixed
  classes): change what the model is asked, at any time.
- **General settings**: the options below, including the kind of classification
  (switching it asks for the question or the classes).
- **Model and API key**: the *Model and API* options below.

| Option | Default | Description |
| --- | --- | --- |
| Kind of classification | chosen at setup | *Fixed classes* or *Free answer*. Switching asks for the classes or the question. |
| Camera | chosen at setup | The camera to analyze. |
| Confidence threshold | 70 % | Fixed classes: under this confidence *Status* is `uncertain`. Both kinds: under it the *Uncertain result* event fires. In free mode *Status* always shows the answer. |
| When to analyze | camera attribute if `timestamp` exists, else interval | *When the camera attribute changes*, *At a fixed interval*, *Only manually*. |
| Camera attribute to watch | `timestamp` | Attribute whose change means "new snapshot". Don't use `entity_picture`/`access_token`: it changes every 5 minutes even without a new image. |
| Interval | 300 s | Polling interval. Identical images are not analyzed twice. |
| Crop | whole image | Left (x), top (y), width, height in 0–1: only this part of the image is sent. |
| Folder for uncertain snapshots | – | e.g. `/media/remote_snapshot_classifier/uncertain`. Must be an allowed folder (`/media` is allowed by default). Files are named after the answer and its percentage. |
| **Model and API key** (menu entry) | | |
| New API key | – | Leave empty to keep the current one. |
| Model | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | Any vision model of the API. |
| API address | `https://integrate.api.nvidia.com/v1` | Any OpenAI-compatible chat completions API (also a local NIM, vLLM, …). |
| Reasoning | on | The model thinks before answering: more accurate, slower, more tokens. |
| Maximum image size | 1024 px | Longest side of the picture sent. |

The *empty* / *tracked* classes are chosen right after the classes.

## Entities

For a classifier named *Parking*:

| Entity | Description |
| --- | --- |
| `sensor.parking_status` | Fixed: best class, or `uncertain` under the threshold. Free: the answer. Attributes: `best_class` / `answer`, `confidence`, `probabilities` (fixed, % per class), `reason`, `uncertain`, `threshold`, `snapshot_time`, `analyzed_at`, `inference_seconds`, `model`. |
| `sensor.parking_confidence` | Confidence of the best class / of the answer (%). |
| `binary_sensor.parking_occupied` | Fixed classes only: `on` when the "empty" class has a probability below 50 %. |
| `binary_sensor.parking_my_car_present` | Fixed classes only: `on` when the tracked class has a probability of 50 % or more. |
| `button.parking_analyze_now` | Analyze the current snapshot (even if unchanged). |
| `event.parking_uncertain_result` | Fires `uncertain` with the same data as the status, plus `image_path` if saved. |

Example: notify which car is parked (free answer).

```yaml
alias: Parking - which car
triggers:
  - trigger: state
    entity_id: sensor.parking_status
    not_to: [unknown, unavailable]
actions:
  - action: notify.mobile_app_my_phone
    data:
      message: >
        Parked: {{ trigger.to_state.state }}
        ({{ state_attr('sensor.parking_status', 'reason') }})
```

## Action `remote_snapshot_classifier.analyze`

Analyze the camera now (the entities are updated) or a picture from disk (the
entities are not touched), and get the result:

```yaml
action: remote_snapshot_classifier.analyze
data:
  config_entry_id: 0123456789abcdef
  image_path: /media/parking/20261204_101500.jpg  # optional
response_variable: result
```

Useful with *Developer tools → Actions* to try classes and questions on saved
pictures.

## How it works

- Image from the camera (`camera.async_get_image`) → crop → longest side reduced to
  the maximum size → JPEG → sent with the prompt to the chat completions API
  (`/chat/completions`, image as base64 `image_url`).
- The prompt lists the classes with their descriptions (or the question) and asks
  for a JSON answer with the probabilities (or answer and confidence) and a short
  reason, in the language of Home Assistant. The reasoning of the model is
  switched with `chat_template_kwargs.enable_thinking` and `/think` / `/no_think`.
- The answer is parsed tolerantly (reasoning blocks, code fences, different case);
  probabilities are normalized to 100 %.
- If the model runs out of tokens while reasoning (it happens with busy pictures,
  e.g. counting people), the same request is sent again with reasoning off.
- A refused API key (401/403) asks for a new one (*Reconfigure* notification).
  Too many requests (429) and timeouts make the entities unavailable until the next
  analysis.

The probabilities are the model's own estimate, not calibrated like those of a
trained classifier: tune the threshold looking at a few days of results.

## Troubleshooting

- **Always uncertain / wrong class**: add details to the class descriptions and the
  context, use the crop, turn reasoning on.
- **Free answers that change wording** (*"grey Panda"*, *"Fiat Panda, grey"*): ask
  for a precise format in the question, or switch to fixed classes.
- **Unavailable with "429"**: you hit the rate limit; analyze less often.
- **"The API key was refused" when saving the options**: the browser may fill in
  the *New API key* field with your Home Assistant password; empty it.
- **Model not found**: check the model name on build.nvidia.com (*View code* shows
  it) and the API address.
- Debug logs (they include the raw answers of the model):

  ```yaml
  logger:
    logs:
      custom_components.remote_snapshot_classifier: debug
  ```

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest
```

## License

[MIT](LICENSE). NVIDIA, Nemotron and build.nvidia.com are trademarks of NVIDIA;
this project is not affiliated with or endorsed by NVIDIA. Using the NVIDIA API is
subject to NVIDIA's terms.
