"""Microphones: list them for Settings and find the one you picked.

Saved by name, not number: Windows renumbers devices when you plug things in.
An empty name means the Windows default microphone.

Windows lists every mic once per audio API. Names come from WASAPI (full names);
recording opens the same mic through MME, which converts to our 16 kHz for us
(MME cuts names to 31 characters, so it's matched by prefix).
"""

from __future__ import annotations

SKIP = ("Sound Mapper", "Primary Sound Capture")


def _apis(sd) -> dict[str, int]:
    return {a["name"]: i for i, a in enumerate(sd.query_hostapis())}


def _inputs(sd, api: int | None):
    return [(i, d["name"]) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0 and (api is None or d["hostapi"] == api)
            and not any(s in d["name"] for s in SKIP)]


def list_inputs() -> list[str]:
    """Microphone names, each once."""
    try:
        import sounddevice as sd

        apis = _apis(sd)
        api = apis.get("Windows WASAPI", apis.get("Windows DirectSound"))
        names = [n for _, n in _inputs(sd, api)]
    except Exception:
        return []
    seen: set[str] = set()
    return [n for n in names if not (n in seen or seen.add(n))]


def resolve(name: str | None) -> int | None:
    """Device index to record from, or None for the default (also if it's unplugged)."""
    if not name:
        return None
    try:
        import sounddevice as sd

        apis = _apis(sd)
        mme = [(i, n) for i, n in _inputs(sd, apis.get("MME")) if name.startswith(n)]
        if mme:
            return max(mme, key=lambda t: len(t[1]))[0]       # longest prefix = best match
        for api in ("Windows DirectSound", None):
            for i, n in _inputs(sd, apis.get(api) if api else None):
                if n == name:
                    return i
    except Exception:
        return None
    return None
