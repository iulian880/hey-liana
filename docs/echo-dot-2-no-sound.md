# Echo Dot 2nd generation: light turns on but no sound

On our Echo Dot 2 (RS03QR) the ring reacted to the buttons and the software played, but nothing came out of the speaker.
**The cause was mechanical: two spring contacts did not touch the board.** We saw this on one box, so yours may have another cause.

## Check this first

1. Turn the volume up with the + button, and check in the Alexa app, if you still use it, that no Bluetooth speaker is connected.
2. Plug headphones or a speaker into the AUX socket.
   - **AUX works, the speaker does not:** the software and the audio chip are fine. Look at the contacts below.
   - **AUX is silent too:** the fault is somewhere else, and this page will not help.

## The contacts

The speaker sits in the black base. It touches the board only through two small springs, marked P1 and P2, beside the orange ribbon.

1. Unplug the Echo.
2. Open the base. Ours has four T8 screws.
3. Lift the two springs a little, gently. Do not pull the ribbon.
4. Close it and tighten the screws evenly.

## What we measured

A 900 Hz test tone, heard by the Echo's own microphones, went from -115 dBFS before to -11 dBFS after.

## Sound works, but it is muffled

Above about 900 Hz our box is 7 to 12 dB quieter than between 300 and 700 Hz. Hey Liana corrects for this; the numbers are in
[what we found out about the Echo Dot 2](FINDINGS.md#4-muffled-sound).

This page is part of [Hey Liana](https://github.com/iulian880/hey-liana), which replaces Alexa with Claude on an unlocked Echo Dot 2.
Did it help, or was it something else? [Tell us](https://github.com/iulian880/hey-liana/discussions).
