# Training "Hey Liana"
The result is `out/hey_liana.tflite` + `.json` (also in `cable/echo/models/`). Downloads and features were deleted; the scripts make them again.

1. `git clone https://github.com/OHF-Voice/micro-wake-word mww`, check out the commit in `microwakeword.commit`, apply `microwakeword.patch`. Python 3.12 in `env/`: microwakeword, tensorflow, piper-tts, tensorboard.
2. Into `data/`: speech, no_speech, dinner_party, dinner_party_eval from the Hugging Face set `kahrendt/microwakeword`.
   Into `sounds/`: FLEURS `ro_ro`, `mchl914/fma_xsmall`, `davidscripka/MIT_environmental_impulse_responses` (16 kHz, as `rir/`). `to16k.py` converts; `sounds/babble` is a third of the FLEURS dev set.
3. Piper voices into `voices/`: libritts_r, vctk, paola, riccardo, sharvard, davefx, faber, Liana high.
4. `say.py` (calls and lookalikes), `own.py` (the assistant's own voice), `features.py yes|no|ro|ro_eval`, `config.py`, `train.sh`.
5. `waketest.py` and `test2.py` measure it.

The model is for non-commercial use (CC BY-NC 4.0), as the voice Liana is. See [the licences](../THIRD_PARTY.md).
