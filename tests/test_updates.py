"""Finding, offering and installing new versions. Nothing here goes online or opens an installer."""

import hashlib
import threading
from types import SimpleNamespace

import pytest

import updates
from ui.webui import WebUI


def release(tag="v2.0.0", **changes):
    asset = {"name": "AirspaceSetup.exe", "size": 5, "digest": "sha256:" + "a" * 64,
             "browser_download_url": updates.FILES + f"{tag}/AirspaceSetup.exe"} | changes
    return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [asset]}


def test_only_a_newer_release_with_a_proper_installer_counts():
    assert updates.read_release(release("v1.10.0"), "1.9.3").version == "1.10.0"
    assert updates.read_release(release("v1.9.3"), "1.9.3") is None
    assert updates.read_release(release("v1.9.2"), "1.9.3") is None
    assert updates.read_release(release("nightly"), "1.9.3") is None
    assert updates.read_release(release() | {"prerelease": True}, "1.0.0") is None
    assert updates.read_release(release() | {"assets": []}, "1.0.0") is None
    assert updates.read_release(release(digest=None), "1.0.0") is None
    assert updates.read_release(release(browser_download_url="https://example.com/AirspaceSetup.exe"), "1.0.0") is None


def serve(monkeypatch, body):
    import requests

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def raise_for_status(self): pass
        def iter_content(self, n): yield from (body[:3], body[3:])

    monkeypatch.setattr(requests, "get", lambda *a, **k: Reply())


def test_a_download_must_match_githubs_fingerprint(tmp_path, monkeypatch):
    good = updates.Update("2.0.0", "u", 5, hashlib.sha256(b"hello").hexdigest())
    serve(monkeypatch, b"hello")
    seen = []
    assert updates.download(good, seen.append, tmp_path).read_bytes() == b"hello" and seen[-1] == 100
    (tmp_path / updates.INSTALLER).unlink()
    for bad in (b"hellx", b"hell", b"hello and more"):
        serve(monkeypatch, bad)
        with pytest.raises(ValueError):
            updates.download(good, folder=tmp_path)
        assert not list(tmp_path.iterdir())


class UI:
    def __init__(self, *answers):
        self.answers, self.idle, self.said = list(answers), True, []

    def offer_update(self, version): return self.answers.pop(0)
    def show_note(self, text): pass
    def say(self, text, kind): self.said.append(kind)


def test_later_means_later_but_talking_over_it_asks_again():
    up = updates.Updater(UI("", "Later", "never asked"))
    up.offer()                                  # nothing new
    up.new = updates.read_release(release(), "1.0.0")
    up.ui.idle = False
    up.offer()                                  # you're busy
    assert len(up.ui.answers) == 3
    up.ui.idle = True
    for _ in range(4):
        up.offer()
    assert up.ui.answers == ["never asked"]


def test_update_installs_only_once_nothing_is_going_on(tmp_path, monkeypatch):
    ui, opened = UI("Update"), []
    monkeypatch.setattr(updates, "INSTALLED", True)

    def fake_download(update, on_percent):
        ui.idle = False                         # you start a request while it downloads
        threading.Timer(0.3, lambda: setattr(ui, "idle", True)).start()
        return tmp_path / "x.exe"

    def fake_open(path):
        opened.append(ui.idle)
        return SimpleNamespace(wait=lambda: 5)  # the installer gave up

    monkeypatch.setattr(updates, "download", fake_download)
    monkeypatch.setattr(updates, "open_installer", fake_open)
    up = updates.Updater(ui)
    up.new = updates.read_release(release(), "1.0.0")
    up.offer()
    assert opened == [True] and ui.said == ["error"] and up.error and up.state == ""


def window():
    ui = WebUI.__new__(WebUI)
    ui.flower = ui.ring = SimpleNamespace(set=lambda **k: None, set_active=lambda on: None)
    ui._pending_ask, ui._offering, ui._state, ui._mic, ui.setup_step, ui._bar_open = None, False, "idle", False, 0, None
    ui._send = ui._show_bubble = ui.hide_float = lambda *a: None
    return ui


def test_the_question_goes_away_by_itself_or_when_you_start_a_request(monkeypatch):
    ui = window()
    assert ui.idle
    monkeypatch.setattr("ui.webui.UPDATE_OFFER_SECONDS", 0.05)
    assert ui.offer_update("2.0.0") == "Later" and ui.idle
    monkeypatch.setattr("ui.webui.UPDATE_OFFER_SECONDS", 5)
    for act, expected in ((lambda: ui.set_state("thinking"), ""), (lambda: ui.answer("Update"), "Update")):
        ui._state = "idle"
        threading.Timer(0.1, act).start()
        assert ui.offer_update("2.0.0") == expected
