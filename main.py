"""Airspace: control your computer by voice or text.

    python main.py               the app (floating bar at the top of the screen)
    python main.py --terminal    same thing, in this terminal instead of a window
    python main.py --task "..."  run one typed task, then exit
    python main.py --mic-test    record 5 seconds to check the microphone
"""

from __future__ import annotations

import argparse
import faulthandler
import os
import sys
import threading
import time
from pathlib import Path

from paths import APP, DATA, VERSION


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="Airspace", description="Control your computer by voice or text.")
    p.add_argument("--config", default=str(APP / "config.yaml"), help="settings file (default: config.yaml)")
    p.add_argument("--confirm", choices=["risky", "all", "never"], help="override confirmations")
    p.add_argument("--terminal", action="store_true", help="use this terminal instead of the window")
    p.add_argument("--task", help="run one typed task and exit (no voice)")
    p.add_argument("--mic-test", action="store_true",
                   help="record 5 seconds from your mic to runs/mic_test.wav")
    p.add_argument("--quit", action="store_true", help="close a running Airspace (the installer uses this)")
    p.add_argument("--self-test", metavar="FILE", help="check the app has all its parts; write the result to FILE")
    p.add_argument("--version", action="version", version=VERSION)
    return p


def log_to_file(folder: Path) -> None:
    """Without a console (pythonw), errors would vanish: keep them, and why the app closed,
    in runs/app.log."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "app.log"
    if path.exists() and path.stat().st_size > 1_000_000:
        path.unlink()
    out = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = out
    faulthandler.enable(out)


def note(text: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S "), text, flush=True)


def main(argv: list[str] | None = None) -> int:
    from control import focus

    # Must happen before anything touches the screen, so pixels and clicks line up.
    focus.enable_dpi_awareness()
    args = build_parser().parse_args(argv)
    if args.self_test:
        import selftest

        return selftest.run(Path(args.self_test).resolve())
    if args.quit:
        from ui import win32

        win32.close_other_instances()
        return 0
    os.chdir(DATA)  # runs/ goes here, next to .env and settings.json

    from config import load_config
    from settings_store import apply_user_settings, load_keys

    load_keys()
    cfg = load_config(args.config)
    apply_user_settings(cfg)
    if args.confirm:
        cfg.agent.confirm = args.confirm

    if args.mic_test:
        return mic_test(cfg)

    from app import Engine, TerminalUI
    from inbox import Inbox

    inbox = Inbox()
    if args.task:
        ui = TerminalUI(inbox)
        ui.start_input()  # for confirmations
        return Engine(cfg, inbox, ui, use_voice=False).run_once(args.task)

    if args.terminal:
        ui = TerminalUI(inbox)
        ui.start_input()
        ui.say("Airspace (terminal). Esc Esc ends a session.", "info")
        Engine(cfg, inbox, ui).run()
        return 0

    from ui import win32
    from ui.webui import WebUI
    from updates import Updater

    if sys.stderr is None:
        log_to_file(Path(cfg.agent.runs_dir))
    replaced = win32.close_other_instances()   # a new launch replaces an older one
    note("started" + (", replacing an older copy" if replaced else ""))
    ui = WebUI(inbox)
    engine = Engine(cfg, inbox, ui)
    ui.engine = engine
    ui.updater = Updater(ui)
    worker = threading.Thread(target=engine.run, daemon=True)

    def started() -> None:
        worker.start()
        ui.updater.start()

    try:
        ui.run(on_start=started)  # the window owns the main thread until you close it
    except KeyboardInterrupt:
        pass
    note(f"closed: {ui.closed_by or 'the window was closed from outside the app'}")
    inbox.quit()
    worker.join(timeout=3)
    return 0


def mic_test(cfg) -> int:
    import wave

    import numpy as np

    from voice.live_mic import LiveMic

    chunks: list[bytes] = []
    mic = LiveMic(chunks.append, cfg.voice.sample_rate, cfg.voice.input_device)
    print(f"Say something. Recording 5 seconds from: {cfg.voice.input_device or 'the Windows default mic'}")
    mic.start()
    time.sleep(5)
    mic.stop()
    path = Path(cfg.agent.runs_dir) / "mic_test.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(cfg.voice.sample_rate)
        w.writeframes(b"".join(chunks))
    loudest = int(np.abs(np.frombuffer(b"".join(chunks), np.int16).astype(int)).max(initial=0))
    print(f"Saved {path.resolve()}. Loudest: {loudest / 327.68:.0f}%"
          + ("  (almost silent: check the mic)" if loudest < 300 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
