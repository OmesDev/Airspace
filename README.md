# Airspace

Control your Windows PC by talking or typing. Gemini Live hears you, sees your screen and
drives the mouse and keyboard for you, starting while you're still talking.

## Install it

1. Download [AirspaceSetup.exe](https://github.com/OmesDev/Airspace/releases/latest/download/AirspaceSetup.exe)
   (Windows 11).
2. Open it. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**:
   the installer isn't signed yet.
3. Start **Airspace** from the Start menu or the desktop icon, and paste your own Gemini API key.

When a new version is released, Airspace asks if you want to update, then downloads it, installs it
and opens again. You can also check in Settings > About. Versions before 1.2.0 can't do this: run the
newer installer once. To remove it, use Windows Settings > Apps.

## Use it

A blue flower appears at the top center of your screen, with a small pill under it that
says what's happening. Replies type themselves out in a black box below. The first time, a short
setup asks for your API key, tests your microphone and lets you try a request. You can run it
again from Settings > About.

| You do | It does |
|---|---|
| Hold **Ctrl+Alt**, click the **flower**, or click the words under it to type | Starts a request |
| Speak or type at any time, even mid-task | Uses it as a new or corrected instruction and re-plans |
| Press **Esc twice**, click **stop**, or say/type "stop" | Ends the session (mic off) |
| Slam the mouse into a screen corner | Emergency stop |
| Point at the flower | Shows the **...** menu (transcript, Settings) and **x** to quit |
| Drag the flower | Moves it |

- A blue ring follows the mouse while the AI is using it. Moving your mouse doesn't stop it.
- Give it a whole job, not just one step: it writes itself a list, works through it (the pill
  shows 2/5) and tells you if anything is left. After a stop, say "carry on with the list".
- Risky actions (deleting, sending, purchases, destructive commands) show
  **Allow / Deny**. Change that in Settings ("Ask before").
- The flower, the messages, the ring and Settings are **hidden from screenshots**, so the AI never
  sees your keys or tries to click them.

## How it works

It uses one model: **Gemini Live** (`gemini-live-1`), with a Gemini API key from
aistudio.google.com. While you talk or it works, your voice and about one picture of the screen
a second are streamed to Google over one connection, plus a list of the active window's buttons,
links and text boxes so it can click exactly. The mic is only on while you hold the talk keys
(or during a hands-free session). Google charges for the time it's active.

To use a different Gemini Live model, change `live_model` in `config.yaml`.

## Run it from the code

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python main.py
```

After that, `Start Airspace.bat` starts it too.

### Build the installer

```powershell
winget install JRSoftware.InnoSetup
.\.venv\Scripts\python installer\build.py
```

This makes `dist\AirspaceSetup.exe`. 
To release a version: change `VERSION` in `paths.py`, commit, then push a tag with the same number
(`git tag v1.0.1`, `git push origin v1.0.1`). GitHub builds the installer and puts it on the Releases page,
and installed copies offer it within about 6 hours. Pushing code without a tag doesn't do that.

## Other ways to run

```powershell
.\.venv\Scripts\python main.py --terminal   # no window; use this terminal
.\.venv\Scripts\python main.py --mic-test   # record 5 seconds to check the microphone
.\.venv\Scripts\python main.py --task "open notepad"
.\.venv\Scripts\python -m pytest            # tests
```

## Where things are saved

In `%LOCALAPPDATA%\Airspace` when installed, or in the project folder when run from the code.
(`config.yaml` stays with the app.)

| File | What |
|---|---|
| `.env` | Your API key (this computer only; never share it) |
| `settings.json` | Choices made in Settings |
| `config.yaml` | Defaults and advanced options (hotkey, step limit, model) |
| `runs/` | A log of what it heard and did, per session (turn off with `agent.save_logs`) |

## Project layout

```
main.py             starts the window (or terminal), loads settings and the key
app.py              the engine: sessions, microphone, settings changes
live_session.py     the Gemini Live connection, its instructions, and running what it asks for
session.py          reading the active window, simple commands without AI, asking first, stopping
inbox.py            merges voice, typing and button clicks into one queue
settings_store.py   saves settings.json and .env
paths.py            where the app's files and yours are, and the version
updates.py          finds, downloads and installs new versions from the Releases page
selftest.py         checks that a built app has all its parts
installer/          builds AirspaceSetup.exe
desktop/            the tools the AI uses: windows, tabs, apps, clicking, typing
voice/              talk keys and microphone
control/            screen pictures, mouse/keyboard, Esc-Esc/takeover watchdog
ui/                 flower.py (the flower and pill), webui.py (windows) + web/ (message, menu and settings pages)
tests/
```

## Known limits

- Primary monitor only.
- No spoken replies; answers appear under the flower and in the transcript.
