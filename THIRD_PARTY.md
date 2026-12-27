# What is not ours, and its licence

The code in this repository is under the [MIT licence](LICENSE), except for the files below.

## In this repository

| Files | From | Licence |
| :--- | :--- | :--- |
| `cable/echo/start_animation.sh`, `cable/echo/stop_animation.sh` | [echolocal](https://github.com/ygelfand/echolocal) 0.0.19, © 2026 Yuri Gelfand | MIT, text below |
| `cable/echo/models/hey_jarvis.*`, `hey_mycroft.*`, `okay_nabu.*` | [micro-wake-word-models](https://github.com/esphome/micro-wake-word-models), by Kevin Ahrendt | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) |
| `cable/echo/models/hey_liana.*` | trained here, partly with the voice Liana | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/): **no commercial use** |
| `wake-training/microwakeword.patch` | a change to [microWakeWord](https://github.com/OHF-Voice/micro-wake-word) | Apache-2.0 |
| `bridge/fixtures/**/*.wav` | spoken by the Piper voice Mihai | made for the tests, MIT |

"Hey Liana" was trained with speech from [Piper voices](https://huggingface.co/rhasspy/piper-voices) and
[Liana](https://huggingface.co/eduardem/piper-liana-romanian) (CC BY-NC 4.0), Romanian speech from
[FLEURS](https://huggingface.co/datasets/google/fleurs) (CC BY 4.0), and the
[microWakeWord training sets](https://huggingface.co/datasets/kahrendt/microwakeword), music and room echoes, which have terms of
their own. None of those sounds are in this repository.

## Downloaded on your computer, not included

| What | Licence |
| :--- | :--- |
| `echod` and `echolocal` 0.0.19, from the official release, checked by SHA-256 | MIT |
| Voice [Liana](https://huggingface.co/eduardem/piper-liana-romanian), by eduardem | CC BY-NC 4.0: personal use |
| [GigaAM Multilingual v2](https://github.com/salute-developers/GigaAM) speech model | MIT |
| Python packages in `requirements.txt` | each its own |

No Amazon software is in this repository or in its releases.

## MIT licence of echolocal

Copyright (c) 2026 Yuri Gelfand

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the
"Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR
ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
