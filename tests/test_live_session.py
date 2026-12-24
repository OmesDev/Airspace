"""Live mode: the loop around Gemini Live, with a scripted connection and no real desktop."""

import queue
from types import SimpleNamespace

import pytest

import live_session as ls
from config import AgentConfig
from control.watchdog import NullWatchdog
from desktop.tools import Outcome
from desktop.uia import Element
from inbox import Inbox
from schema import UserInput


class Link:
    """Plays back a script: each time results or a question go up, the next events come down."""

    def __init__(self, *rounds):
        self.events = queue.Queue()
        self.rounds = list(rounds)
        self.sent = []

    def _next(self):
        for e in self.rounds.pop(0) if self.rounds else []:
            self.events.put(e)

    def ask(self, text):
        self.sent.append(("ask", text))
        self._next()

    def results(self, answers):
        self.sent.append(("results", [(c["name"], r["ok"], carry) for c, r, carry in answers]))
        self.last = answers
        if any(carry for _, _, carry in answers):
            self._next()

    def context(self, text):
        self.sent.append(("context", text))

    def audio_end(self):
        self.sent.append(("audio_end", None))

    def close(self):
        self.sent.append(("close", None))


def call(name, **args):
    return ("call", [{"id": name, "name": name, "args": args}])


ASKED, FINISHED = ("turn", True), ("turn", False)


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(ls, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(ls, "NOTHING_HEARD_SECONDS", 0.1)
    monkeypatch.setattr(ls, "LAST_WORDS_SECONDS", 0.1)
    monkeypatch.setattr(ls, "NOTHING_MORE_SECONDS", 0.2)
    monkeypatch.setattr(ls.windows, "reclaim_focus", lambda: None)
    front = SimpleNamespace(hwnd=1)
    monkeypatch.setattr(ls.windows, "foreground", lambda: front)

    def build(*rounds, results=None, confirm="never"):
        exe = SimpleNamespace(pg=SimpleNamespace(FailSafeException=RuntimeError), type_text=None)
        s = ls.LiveSession(exe, None, AgentConfig(save_logs=False, confirm=confirm),
                           NullWatchdog(), Inbox(), log=lambda *a: None)
        s.link = Link(*rounds)
        s.front = front
        s.screen_els = [Element(1, "button", "Play", "", (0, 0, 10, 10))]
        s._snapshot = lambda: (
            "Active window: x\n" + ls.LIST_HEADING,
            {i: Element(i, e.kind, e.name, "", e.rect) for i, e in enumerate(s.screen_els, 1)}, (1, "x"))
        s.ran = []
        s.tools.run = lambda n, a: (s.ran.append((n, a)),
                                    (results or {}).get(n, Outcome(True, "ok")))[1]
        return s
    return build


def test_keeps_going_after_a_step_until_the_model_is_finished(make):
    s = make([call("open_url", url="youtube.com"), ASKED], [call("click", id=1), ASKED],
             [("said", "Done."), FINISHED])
    r = s.run(UserInput(text="find a video and play it"))
    assert [n for n, _ in s.ran] == ["open_url", "click"]
    assert (r.status, r.message, r.steps) == ("done", "Done.", 2)


def test_steps_of_one_turn_are_answered_together(make):
    s = make([call("press", keys="ctrl+t"), call("media", action="volume_up"), ASKED], [FINISHED])
    s.run(UserInput(text="new tab for this and turn it up"))
    results = [d for k, d in s.link.sent if k == "results"]
    assert results == [[("press", True, False), ("media", True, True)]]   # one reply to act on
    assert "screen_now" in s.link.last[-1][1] and "screen_now" not in s.link.last[0][1]


def test_steps_after_a_failed_one_are_skipped(make):
    s = make([call("click", id=1), call("type", text="hi"), ASKED], [FINISHED],
             results={"click": Outcome(False, "nope")})
    s.run(UserInput(text="write hi in the box there"))
    assert [n for n, _ in s.ran] == ["click"]


def test_ids_stay_the_same_and_are_never_reused(make):
    s = make()
    s.observe()
    assert list(s.tools.elements) == [1]
    s.screen_els.insert(0, Element(1, "link", "Home", "", (0, 20, 10, 30)))
    s.observe()
    assert {e.name: i for i, e in s.tools.elements.items()} == {"Play": 1, "Home": 2}
    s.screen_els = [Element(1, "button", "Other", "", (0, 0, 10, 10))]
    s.observe()
    assert list(s.tools.elements) == [3]
    assert s._current_id(1) == 1 and 1 not in s.tools.elements    # gone: the click fails


def test_an_element_that_moved_is_still_found(make):
    s = make()
    s.observe()
    s.screen_els = [Element(1, "button", "Play", "", (50, 50, 60, 60))]
    s.observe()
    assert s._current_id(1) == 2


def test_click_is_refused_when_another_window_came_to_the_front(make):
    s = make([call("click", id=1), ASKED], [FINISHED])
    real = s._send_screen
    s._send_screen = lambda link: (real(link), setattr(s.front, "hwnd", 2))
    s.run(UserInput(text="press the play button there"))
    assert s.ran == []


def test_risky_step_asks_first(make):
    s = make([call("type", text="yo", enter=True, risky=True), ASKED], [FINISHED], confirm="risky")
    s.ask = lambda prompt, choices=None: "Deny"
    s.run(UserInput(text="write yo to Sam and send it"))
    assert s.ran == [] and ("results", [("type", False, True)]) in s.link.sent


def test_silence_ends_quietly(make):
    s = make()
    s.mic_open = True
    s.mic_off()
    r = s.run(UserInput(live=True))
    assert r.status == "waiting" and ("audio_end", None) in s.link.sent


def test_a_keyboard_shortcut_with_the_talk_keys_sends_nothing(make):
    s = make()
    link, s.mic_open = s.link, True
    s.mic_off(cancelled=True)
    assert ("close", None) in link.sent and s.run(UserInput(live=True)).status == "waiting"


def test_stop_hangs_up_and_turns_the_mic_off(make):
    s = make([call("press", keys="a")])
    link, off = s.link, []
    s.stop_mic = lambda: off.append(1)
    s.watchdog.stop_event.set()
    assert s.run(UserInput(text="do something long here")).status == "stopped"
    assert off and ("close", None) in link.sent


def test_lost_connection_is_reported(make):
    s = make([("lost", "gone")])
    r = s.run(UserInput(text="do something long here"))
    assert r.status == "failed" and "gone" in r.message


def test_every_live_tool_exists_and_has_a_runner():
    from desktop.tools import Toolbox

    names = {t["name"] for t in ls.live_tools()}
    assert all(hasattr(Toolbox, f"_t_{n}") for n in names - {"todo"})


# -- the engine -------------------------------------------------------------------------
@pytest.fixture
def engine(monkeypatch):
    import app
    from config import load_config

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(app, "save_user_settings", lambda cfg: None)
    said, opened = [], []
    ui = SimpleNamespace(say=lambda *a: said.append(a), ask=None, flash=None, set_state=lambda s: None,
                         update_info=lambda i: None, show_settings=opened.append, said=said, opened=opened)
    return app.Engine(load_config("does-not-exist.yaml"), Inbox(), ui, use_voice=False)


def test_settings_apply_and_hang_up_so_the_next_request_uses_them(engine):
    engine.session.link = link = Link()
    engine.apply_command({"confirm": "never", "input_device": "USB mic", "talk": "hold"})
    assert engine.session.cfg.confirm == "never" and engine.cfg.voice.input_device == "USB mic"
    assert ("close", None) in link.sent and engine.session.link is None


def test_a_missing_key_opens_settings_and_leaves_the_mic_off(engine, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    engine.talk_start()
    assert engine.ui.opened == ["missing_key:GEMINI_API_KEY"] and engine.mic is None


def test_typed_instant_command_skips_the_model(make):
    s = make()
    assert s.run(UserInput(text="next tab")).status == "done"
    assert s.ran == [("press", {"keys": "ctrl+tab"})]
    assert s.run(UserInput(text="again")).status == "done" and len(s.ran) == 2
    assert not s.link.sent


def test_failed_instant_command_falls_back_to_the_model(make):
    s = make([("said", "Opened it another way."), FINISHED],
             results={"switch_to": Outcome(False, "No open window matches")})
    assert s.run(UserInput(text="switch to notepad")).message == "Opened it another way."


# -- a safety refusal mustn't stick to everything said afterwards -----------------------
def test_refusal_starts_a_new_conversation_without_retrying(make):
    s = make([("said", "I'm just a language model and can't help with that."), FINISHED])
    s.link.forget = lambda: s.link.sent.append(("forget", None))
    r = s.run(UserInput(text="tell me about this page"))
    assert r.message == ls.REFUSED
    kinds = [k for k, _ in s.link.sent]
    assert kinds.count("forget") == 1 and kinds.count("ask") == 1


def test_forget_reconnects_without_the_old_conversation():
    import asyncio
    import time
    from contextlib import asynccontextmanager

    handles, sent = [], []

    class Session:
        async def receive(self):
            await asyncio.sleep(60)
            yield None

        async def send_client_content(self, turns, turn_complete):
            sent.append(turns.parts[0].text)

    @asynccontextmanager
    async def connect(model, config):
        handles.append(config["session_resumption"]["handle"])
        yield Session()

    client = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=connect)))
    link = ls.LiveLink(client, "m")

    def wait(n):
        end = time.time() + 3
        while len(sent) < n and time.time() < end:
            time.sleep(0.01)

    link.ask("one")
    wait(1)
    link._handle = "old conversation"
    link.forget()
    link.ask("two")
    wait(2)
    link.close()
    assert sent == ["one", "two"] and handles == [None, None] and link.events.empty()


# -- listening to you while it works ------------------------------------------------------
def test_talking_mid_task_holds_the_next_step_until_you_are_heard(make):
    s = make([call("press", keys="a"), ASKED], [call("press", keys="b"), ASKED])
    real, talked = s._answer_calls, []

    def answer(link):
        real(link)
        if not talked:                       # you hold the keys and start talking
            talked.append(1)
            s.mic_open = True
            s.inbox.put_live()
    s._answer_calls = answer

    def results(answers, original=s.link.results):
        original(answers)
        if "started talking" in answers[-1][1]["result"]:
            for e in (("heard", "no, the other one"), call("press", keys="c"), ASKED):
                s.link.events.put(e)
            s.link.rounds.append([FINISHED])
            s.mic_open = False
    s.link.results = results
    # the talk event has to be seen before the next step, as it is with a real connection
    check = s._check_inbox
    s._check_inbox = lambda link: (check(link), check(link))
    s.run(UserInput(text="do a and then do b please"))
    assert [a["keys"] for _, a in s.ran] == ["a", "c"]


def test_saying_nothing_lets_it_carry_on(make, monkeypatch):
    s = make([call("press", keys="a"), ASKED], [call("press", keys="b"), ASKED], [FINISHED])
    real = s._answer_calls

    def answer(link):
        real(link)
        s._hear_first = not s._held_back and len(s.ran) == 1
    s._answer_calls = answer
    s.run(UserInput(text="do a and then do b please"))
    assert any(k == "ask" and "Carry on" in d for k, d in s.link.sent)


def test_the_same_text_is_not_typed_twice(make):
    s = make([call("type", text="GTA 6", id=1), ASKED], [call("type", text="GTA 6", id=1), ASKED], [FINISHED])
    s.run(UserInput(text="look up gta 6 on there"))
    assert len(s.ran) == 1


def test_waits_for_a_page_that_is_still_loading(make):
    s = make()
    pages = [[f"old {i}" for i in range(20)], [f"half {i}" for i in range(20)]] + \
        [[f"new {i}" for i in range(20)]] * 5
    s._snapshot = lambda: ("x\n" + ls.LIST_HEADING, {
        i: Element(i, "link", n, "", (0, i, 9, i + 9)) for i, n in enumerate(pages.pop(0), 1)}, (1, "x"))
    assert "new 3" in s._settled_screen() and len(pages) == 3


def test_talking_over_a_question_counts_as_no(engine):
    from ui.webui import WebUI

    ui = WebUI.__new__(WebUI)
    import threading
    done, answer, hidden = threading.Event(), [], []
    ui._pending_ask, ui._send, ui.hide_float = (done, answer), lambda e: None, hidden.append
    ui.flower = SimpleNamespace(set=lambda **k: None)
    ui.dismiss_ask()
    assert done.is_set() and answer == [""] and hidden == ["bubble"]
    ui.dismiss_ask()                         # nothing being asked: nothing happens
    assert hidden == ["bubble"]


# -- following through on a job with several parts ------------------------------------------
def todo(**items):
    return call("todo", items=[{"task": k, "status": v} for k, v in items.items()])


def asked(s):
    return [d for k, d in s.link.sent if k == "ask" and "not finished" in d]


def test_stopping_with_parts_left_sends_it_back_to_work(make):
    s = make([todo(a="todo", b="todo"), call("press", keys="a"), ASKED], [("said", "Done."), FINISHED],
             [todo(a="done", b="todo"), call("press", keys="b"), ASKED],
             [todo(a="done", b="done"), ASKED], [("said", "All done."), FINISHED])
    seen = []
    s.on_status = seen.append
    r = s.run(UserInput(text="do part a and then part b"))
    assert [a["keys"] for _, a in s.ran] == ["a", "b"]
    assert len(asked(s)) == 1 and "a; b" in asked(s)[0]
    assert r.message == "All done." and s._todo == []
    assert [t.split()[0] for t in seen] == ["1/2", "2/2"]


def test_going_quiet_with_parts_left_also_sends_it_back(make):
    s = make([todo(a="todo"), call("press", keys="a"), ASKED], [],
             [todo(a="done"), ASKED], [("said", "Done."), FINISHED])
    assert s.run(UserInput(text="do part a of this job")).message == "Done." and len(asked(s)) == 1


def test_it_says_what_is_left_instead_of_claiming_to_be_done(make):
    s = make([todo(a="done", b="todo"), call("press", keys="a"), ASKED], *[[("said", "Done."), FINISHED]] * 5)
    r = s.run(UserInput(text="do part a and then part b"))
    assert len(asked(s)) == ls.MAX_NUDGES
    assert r.message == "I didn't get to everything. Still to do: b."
    # The next request hears about it, but isn't pushed into finishing it.
    s.link.rounds, s.link.sent = [[call("press", keys="z"), ASKED], [("said", "Done."), FINISHED]], []
    assert s.run(UserInput(text="just press z for me now")).message == "Done."
    assert not asked(s) and any("Unfinished list" in str(d) for k, d in s.link.sent if k == "context")


def test_it_is_not_pushed_on_after_a_question_or_after_you_spoke(make):
    s = make([todo(a="todo"), call("press", keys="a"), ASKED], [("said", "Which one?"), FINISHED])
    assert s.run(UserInput(text="do part a of this job")).message == "Which one?" and not asked(s)
    s = make([todo(a="todo"), call("press", keys="a"), ASKED],
             [("heard", "never mind, stop"), ("said", "Okay."), FINISHED])
    assert s.run(UserInput(text="do part a of this job")).message == "Okay." and not asked(s)


def test_a_long_list_may_go_past_the_step_limit_while_it_makes_progress(make):
    rounds = [[todo(**{f"p{j}": "done" if j < i else "todo" for j in range(6)}), call("press", keys=str(i)), ASKED]
              for i in range(6)]
    s = make(*rounds, [todo(p0="done"), ASKED], [("said", "Done."), FINISHED])
    s.cfg.max_steps = 3
    assert s.run(UserInput(text="do all six of these parts")).status == "done" and len(s.ran) == 6
    s = make(*[[call("press", keys=str(i)), ASKED] for i in range(9)])
    s.cfg.max_steps = 3
    r = s.run(UserInput(text="keep pressing until it works"))
    assert r.status == "max_steps" and len(s.ran) == 3


def test_a_greeting_does_nothing_and_a_stuck_word_is_not_typed(make):
    s = make([("said", "Hi!"), FINISHED])
    for e in (("heard", "Hello there."), call("click", id=1), ASKED):
        s.link.events.put(e)
    s._skip_old_calls = lambda link: None
    assert s.run(UserInput(live=True)).message == "Hi!" and s.ran == []
    s = make([call("type", text="W " * 80), ASKED], [("said", "Done."), FINISHED])
    s.run(UserInput(text="write something in the box"))
    assert s.ran == []
    assert not ls._only_small_talk("hey, open youtube") and not ls._stuck_text("ha ha ha")
