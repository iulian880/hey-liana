# What we found out about the Echo Dot 2 (RS03QR, `biscuit`)

December 2026, one box only, with `echolocal` (`echod`) 0.0.19. "Measured" = we saw it on this box.
"Likely" = our best explanation, not proven. Nothing here needs Amazon's files, and none are included.

## 1. Silent speaker: look at the spring contacts first
- Symptom: the ring reacts to + and -, the program plays, no error, no sound. The same with Amazon's own software.
- The speaker sits in the black base and touches the board only through two spring contacts, P1 and P2, beside the orange ribbon.
- Measured: samples reached the audio chip and its registers, mixer and pins looked right, and the AUX jack worked on both
  channels. So the fault was after the chip.
- Fix: base open (T8 screws), springs lifted a little, closed again. A 900 Hz tone went from -115 to -11 dBFS at the Echo's own microphones.
- Lesson: play through AUX early. If AUX works and the speaker does not, it is not the software.

## 2. Microphones can stay cut after `echod` restarts
- Measured once: after stopping and starting `echod` during a sound test, it reported "not muted" but the microphones were cut in hardware.
- Fix: `echod tools mute off`; check with `echod tools mute`. Later restarts did not show it again.

## 3. Voice is 16 kHz, music is 48 kHz
- The voice channel of `echod` turns everything into 16 kHz, streamed or by URL, so nothing above 8 kHz is left of a voice.
- The media player path stays 48 kHz stereo. Amazon's speaker filter ("Speaker EQ") acts on both.

## 4. Muffled sound
- Measured with the box's own microphones: above about 900 Hz it comes out 7-12 dB weaker than 300-700 Hz. No added buzz when louder.
- Fix: the curve in `bridge/clarity.py`, for voice and music. It is fitted by ear and to one box.
- In a four-way listening test the user picked the Piper voice "Liana high" with this curve. With Speaker EQ on it sounded better than off.
- We have no old recording of Alexa, so why it sounded clearer is only a guess: a better voice, plus point 3.

## 5. Installing without touching the boot image
- With SELinux enforcing, the official installer would rewrite the boot partition and system files. There is an open report
  (echolocal #222) of an Echo of the same build that no longer started, so we did not use it. We never tried it ourselves.
- Our way: one init file in the system, the rest under `/data/misc/echolocal`; boot stays as it was (`cable/install.py`).
- The bootloader hands the system over on a read-only disk. If the box restarts while the system is still open for writing,
  that slot panics at every start until it is mounted for writing once from recovery. Close it before any restart.
- Warning: the thread of #222 also holds a malicious PowerShell command. Run nothing pasted from there.

## 6. Finding the box from Windows
- Windows does not resolve `echo-dot.local`; `cable/run.py` asks by mDNS for `_esphomelib._tcp`.
- After a restart the box announced itself but the PC heard nothing, although port 6053 was open. So the last good address is tried first.

## 7. Our own wake word, "Hey Liana"
- microWakeWord, trained on the PC's processor in about 35 minutes. Voices from Piper only, no recordings of people calling it.
  14,203 calls and 8,083 lookalikes and other phrases, mixed with music, rooms, speech; plus Romanian speech (FLEURS).
- Results at the box's threshold 0.85:

| Test | Hey Liana | Hey Jarvis (stock) |
|---|---|---|
| Called in loud noise | 83 % | not tested |
| Called in quiet, by voice | 89-100 % | not tested |
| Wakes per hour of Romanian speech (1.3 h) | 1.6 | 0 |
| Wakes per hour of dinner party talk (5.3 h) | 0.75 | 0.56 |
| Lookalikes in noise that woke it | 2.6 % | not tested |

- The quiet test and the test with the assistant's own voice used sounds also used in training, so those numbers flatter it.
  The noisy test used unseen recordings, but the same voices.
- It mixes up "Hei, Diana" and "Hei, Ioana". On the box itself: 10 of 10 calls, none in 95 s of Romanian.
- `echod tools wake` prints DETECTED at every step, even at score 0: read the score, not the word.
- Memory: the trainer's checks loaded hours of audio at once and filled 32 GB. `wake-training/microwakeword.patch` does it in parts.

## 8. Claude API
- Web search refuses `"country": "RO"` in `user_location` (error 400). Leave the country out and keep the timezone.
- Measured, Opus 5.6 at low effort: about 3 cents for the first question, 0.3-1 cent for the next ones while the cache is warm.

## 9. Liana high on the processor
- With onnxruntime's default threads 6.2 s of speech took 3.7 s to make; with 8 threads 7.2 s of speech took 1.4 s.
  On this 20-thread processor more threads were slower. The bridge also speaks each sentence while the next is made.
