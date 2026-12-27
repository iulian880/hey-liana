<div align="center">

<img src="docs/assets/banner.png" alt="Hey Liana: an old Echo Dot, without Alexa. Speaks Romanian, thinks with Claude." width="860" />

### Say "Hey Liana" to a 2016 Echo Dot and talk to Claude, in Romanian.

Got an old Echo Dot in a drawer? Hey Liana replaces Alexa on an unlocked **Amazon Echo Dot 2** (2nd generation, RS03QR, codename `biscuit`), on top of [echolocal](https://github.com/ygelfand/echolocal). Your Windows PC turns speech into text and makes the voice; only text goes to Claude. It needs no Home Assistant and no Amazon account.

[![Tests](https://github.com/iulian880/hey-liana/actions/workflows/tests.yml/badge.svg)](https://github.com/iulian880/hey-liana/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/iulian880/hey-liana?style=flat&labelColor=07111C&color=1B70E2)](https://github.com/iulian880/hey-liana/releases/latest)
![Echo Dot 2](https://img.shields.io/badge/Echo%20Dot%202-RS03QR-55DCFF?style=flat&labelColor=07111C)
![Python](https://img.shields.io/badge/Python-3.11%20to%203.14-1B70E2?style=flat&labelColor=07111C)
![Language](https://img.shields.io/badge/speaks-Romanian-F4B860?style=flat&labelColor=07111C)
[![Licence](https://img.shields.io/badge/code-MIT-34D399?style=flat&labelColor=07111C)](LICENSE)

**[🚀 Setup](docs/SETUP.md)** · **[📖 Manual (RO)](docs/MANUAL.ro.md)** · **[🔬 What we found in the Dot 2](docs/FINDINGS.md)** · **[🎙️ Train your own wake word](wake-training/README.md)** · **[💬 Questions](https://github.com/iulian880/hey-liana/discussions)**

</div>

> [!WARNING]
> **Tried on one Echo Dot 2.** Unlocking and installing write to the Echo and can leave it unable to start. The installer refuses any other model or system build. Read [Setup](docs/SETUP.md) first.

## ✨ Why Hey Liana

| | |
| :--- | :--- |
| 🇷🇴 **Romanian from the start** | Speech recognition, voice, wake word and answers are all chosen for Romanian. It also knows how to say Spotify, WhatsApp and other foreign names. |
| 🧠 **Claude is the brain** | News with sources, weather, questions that follow from one another. In our tests the first question cost about 3 cents, the next ones 0.3 to 1 cent. |
| 🔒 **Your voice stays at home** | The wake word runs on the Echo, the speech recognition and the voice on your PC. Claude gets text: the question, and what the tools read for the answer. |
| 🎵 **Music from the Echo only** | Plays from YouTube Music, with your own account. The PC stays silent, and its notifications never reach the Echo. |
| 💻 **It works on your PC** | "Deschide Spotify", "Dă volumul la 30", or a task for Claude Code, such as moving files. |
| ✋ **It asks first** | Shutting down, restarting, any task for Claude Code and opening a door need a clear "da". The program asks, not the model. |
| 📱 **An app for your phone** | A page served by your PC, at home only: music, chat, timers, alarms, PC buttons and what Claude cost. |

## 🗣️ What you can say

| You say | What happens |
| :--- | :--- |
| *Ce știri sunt azi?* | Claude searches the web and names its sources |
| *Plouă mâine la Cluj?* | Weather from Open-Meteo, no key needed |
| *Trezește-mă la șapte în zilele de lucru* | An alarm kept in the Echo, which rings with the PC off |
| *Pune muzică de petrecere* | Music on the Echo |
| *Unde a rămas sesiunea de la site?* | Reads your Claude Code sessions on the PC, and can continue them |
| *Stinge lumina în living* | Home Assistant, if you have one. Off by default |

## 🔁 How it works

```mermaid
flowchart LR
  subgraph E["🔵 Echo Dot 2"]
    W["Hears “Hey Liana”"]
    S["Speaker and light"]
  end
  subgraph P["💻 Your PC"]
    T["Speech to text<br/>GigaAM, graphics card"]
    B["Brain and tools"]
    V["Voice<br/>Piper, processor"]
    M["Music, phone app"]
  end
  C["☁️ Claude API"]
  W -- "sound, home network" --> T --> B
  B -- "text only" --> C --> B
  B --> V -- sound --> S
  B --> M --> S
```

The Echo runs [echolocal](https://github.com/ygelfand/echolocal), which speaks the ESPHome protocol. The PC connects to it as Home Assistant would.

---

## 📱 The phone app

Real screens with invented data. The interface is in Romanian.

<table>
  <tr>
    <td width="25%"><img src="docs/assets/app-music.png" alt="Music screen with a volume ring, a song and a search box" /><br /><b>Music.</b> The ring is the volume of the Echo.</td>
    <td width="25%"><img src="docs/assets/app-talk.png" alt="Chat with Liana" /><br /><b>Liana.</b> What was said out loud, and a place to write.</td>
    <td width="25%"><img src="docs/assets/app-clock.png" alt="Timers and alarms" /><br /><b>Clock.</b> Timers and alarms.</td>
    <td width="25%"><img src="docs/assets/app-pc.png" alt="PC buttons" /><br /><b>PC.</b> Apps, sound, lock, sleep, shut down.</td>
  </tr>
</table>

---

## 🚀 Quick start

You need an **unlocked** Echo Dot 2 (RS03QR), a Windows PC that stays on, and API credit from Anthropic. The full guide, with the risks, is in **[docs/SETUP.md](docs/SETUP.md)**.

```powershell
git clone https://github.com/iulian880/hey-liana
cd hey-liana
.\INSTALEAZA.cmd                                      # packages, models (about 1.2 GB) and checks; no Echo needed
.\.venv\Scripts\python.exe cable\cable.py check       # looks at the Echo, changes nothing
.\.venv\Scripts\python.exe cable\cable.py talk        # a trial from its memory; "off" ends it
```

The trial answers with a pretend brain, free of charge. Install it for good only if the trial works.

## 🎯 "Hey Liana", measured

We trained the wake word on the PC in about 35 minutes, from computer voices only. At the Echo's threshold of 0.85:

| Test | Hey Liana | Hey Jarvis (stock) |
| :--- | ---: | ---: |
| Heard in loud noise | 83 % | not tested |
| False wakes per hour of Romanian speech (1.3 h) | 1.6 | 0 |
| False wakes per hour of dinner talk (5.3 h) | 0.75 | 0.56 |

So it wakes by mistake more often than the stock word, mostly at names such as Diana or Ioana. "Hey Jarvis" stays on the Echo as a spare: `PORNESTE.cmd --wake-word hey_jarvis`.

## 🔬 What we found in the Echo Dot 2

- **A silent speaker can be two bent springs.** Everything looked right in software; the contacts did not touch.
- **Voice is 16 kHz, music 48 kHz.** That is one reason a replacement voice sounds duller than its music.
- **Above about 900 Hz the box is 7 to 12 dB quieter.** We measured it with its own microphones and correct for it.
- **It can be installed without touching the boot image.**

No sound from your Echo Dot 2? Start with [the light turns on but there is no sound](docs/echo-dot-2-no-sound.md). The details, and what is only a guess, are in **[docs/FINDINGS.md](docs/FINDINGS.md)**.

## 🧪 Where it stands

| Works on the real Echo | Not tried yet, or only offline |
| :--- | :--- |
| Wake word, conversation, weather | Home Assistant devices |
| Music, setting an alarm by voice | The app on a real phone |
| Clearer voice and music | Another Echo, or another system build |

More than 400 offline tests run on every change. They need no Echo and make no paid call.

<details>
<summary><b>Know before you start</b></summary>

<br />

- **The PC has to be on.** Only alarms already set ring without it.
- **The Echo does not know who is speaking.** Anyone in the house can give orders; the risky ones ask first.
- **The app is plain HTTP on your home network.** It does not answer from outside.
- **Music depends on the YouTube Music page** and can break when Google changes it. Without Premium there are ads.
- **Claude Opus 5.6 needs Anthropic to keep the data for 30 days.**
- **The voice Liana and the "Hey Liana" model are for non-commercial use** ([licences](THIRD_PARTY.md)).
- Messages, comments in the start files and the app are in Romanian; the code is in English.

</details>

## ❓ Questions people ask

**Can I use it on an Echo Dot 3 or an Echo Show?** Not as it is. The installer accepts only the Echo Dot 2. [echolocal](https://github.com/ygelfand/echolocal) supports more models, with Home Assistant.

**Does it unlock (jailbreak) the Echo?** No. That is the work of [firebreak](https://github.com/bboe/firebreak), and it comes first.

**Can it speak another language?** Not tried. You would need a Piper voice (`TTS_VOICE`), the language of the speech model (`STT_LANGUAGE`), a stock wake word such as `hey_jarvis`, and a translation of the fixed phrases and the app.

**Is it free?** The programs are. The answers from Claude are paid through the API, by use.

**I made one, or I am stuck.** Tell us in [Discussions](https://github.com/iulian880/hey-liana/discussions).

## 🇷🇴 Pe scurt, în română

Asistent vocal în limba română pe un Amazon Echo Dot 2 vechi, deblocat, cu Claude și fără Alexa. Îi spui „Hey Liana” și îi vorbești normal. Vezi [manualul în română](docs/MANUAL.ro.md).

## 🧱 What is where

| Folder | What it does |
| :--- | :--- |
| `brain/` | Claude, its tools, music, alarms, the server of the phone app |
| `bridge/` | The Echo's protocol, speech to text, the voice and its correction |
| `cable/` | The trial, the installation on the Echo, the start over Wi-Fi |
| `app/` | The phone app |
| `windows/` | Installation and checks on the PC |
| `wake-training/` | How "Hey Liana" was trained |

<details>
<summary><b>Run the tests</b></summary>

```powershell
foreach ($part in "brain", "bridge", "windows", "cable") { .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s $part }
```

The music tests open a Chrome or Edge window for a moment.

</details>

## 🙏 Thanks

- [amonet](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-dot-2nd-gen-2016-biscuit.4761416/) by R0rt1z2 and [firebreak](https://github.com/bboe/firebreak) by bboe, for the unlock
- [echolocal](https://github.com/ygelfand/echolocal) by ygelfand, for everything that runs on the Echo
- [microWakeWord](https://github.com/OHF-Voice/micro-wake-word) and [Piper](https://github.com/OHF-Voice/piper1-gpl), and [eduardem](https://huggingface.co/eduardem/piper-liana-romanian) for the voice Liana
- [GigaAM](https://github.com/salute-developers/GigaAM) for the speech model

With Home Assistant, more Echo models or several Echoes in a house, look at [EchoMuse](https://github.com/wilbowes/EchoMuse) or at echolocal itself.

Built with Claude Code. The code is under the [MIT licence](LICENSE); [other parts have their own](THIRD_PARTY.md). Not affiliated with Amazon, Google or Anthropic.
