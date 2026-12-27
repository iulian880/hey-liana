# Setup: Claude on an unlocked Echo Dot 2

> **Caution.** Unlocking and installing write to the Echo. If something goes wrong it may no longer start. We did this on **one** Echo.
> Do it only on a box you own and can afford to lose, and keep the backups the unlock tool makes.

## What you need

- **Echo Dot 2**, model RS03QR on the base, with system build `0013759592580` (NS65751). `cable.py check` reads it. The installer refuses
  any other build, because we have not checked one.
- **Already unlocked, with root over `adb`.** That is a separate project: [firebreak](https://github.com/bboe/firebreak) and its
  [XDA thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-dot-2nd-gen-2016-biscuit.4761416/). We ran it on a Mac.
  Until Alexa is gone, keep the Echo off Wi-Fi: an update could close the way in.
- **A Windows 10 or 11 PC** that stays on, with about 4 GB free. Speech recognition uses the graphics card through Vulkan, or the processor.
- **A USB data cable** and `adb`: `winget install Google.PlatformTools`.
- **An Anthropic Console account with credit.** A Claude Pro plan does not include API use.

## 1. The PC

Double-click `INSTALEAZA.cmd`. It installs Python if needed, the packages, the speech model (828 MB) and the voice (114 MB), then
checks each part and writes `RAPORT.txt`. It touches no Echo and pays for nothing. A step can be left out: `INSTALEAZA.cmd --skip account`.

If Windows asks about Python and the network, allow **private** networks: the Echo has to reach the PC for music.

## 2. A trial that installs nothing

Echo on the cable, straight into the PC, no hub:

```powershell
.\.venv\Scripts\python.exe cable\cable.py check   # reads only
.\.venv\Scripts\python.exe cable\cable.py talk    # runs from the Echo's memory, with a free pretend brain
.\.venv\Scripts\python.exe cable\cable.py off     # restarts it as it was
```

When it says `waiting for turns`, say **"Hey Liana"** and ask something. If you hear nothing, see [no sound from the Echo Dot 2](echo-dot-2-no-sound.md).

## 3. For good

```powershell
.\.venv\Scripts\python.exe cable\install.py on    # "off" takes it out again
```

It adds one file to the Echo's system, `/init.base.rc`, and keeps the rest in `/data/misc/echolocal`. The boot image is not touched.
**Do not pull the cable while it runs.** If it says the system was left open for writing, run the same command again before any restart.
We have used `on` on the real box; `off` is tested only on a simulated one.

The key of the Echo is written to `cable/echo.json`. Keep it private.

## 4. Wi-Fi

1. From the official [echolocal 0.0.19 release](https://github.com/ygelfand/echolocal/releases/tag/0.0.19) take
   `echolocal_windows_x86_64.exe`, compare it with `checksums.txt`, and save it as `models\echolocal-0.0.19.exe`.
2. Run `WIFI.cmd`, pick your network and type the password. It is not shown or kept on the PC. WPA3-only networks do not work.

Use only its `wifi` command here. Its own installer works in another way and does not fit with step 3.

> **Warning.** Never run commands pasted from issues or chats. The thread of echolocal issue #222 holds a malicious PowerShell command.

## 5. Claude

Sign in with the [Anthropic CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart): `ant auth login`. If `ant.exe` is in
`%USERPROFILE%\.local\bin`, `CONECTEAZA-CLAUDE.cmd` does the same. An `ANTHROPIC_API_KEY` works too.

**From here every question costs money.** Set a spending limit in the Console, and leave auto-reload off if you want a hard stop.
Tasks on the PC go through Claude Code with your subscription, not through this credit.

## 6. Start it

- `PORNESTE.cmd` starts the assistant with Claude (paid). Keep its window open.
- `.\.venv\Scripts\python.exe cable\run.py` does the same with the free pretend brain.
- To start it with Windows, put a shortcut to `PORNESTE.cmd` in the folder that `shell:startup` opens.

Your town, for weather questions: `setx HOME_CITY "Cluj-Napoca"`.

## The phone app

On the same Wi-Fi, open `http://jarvis.local:8765` (the name is older than Liana), or the address shown in the window. Say *„Hey Liana, dă-mi codul pentru telefon”*,
type the six digits, then add the page to the home screen.

More, in Romanian: [the manual](MANUAL.ro.md).
