"""Regression: TUI gateway stdin loop must survive Windows ``OSError [Errno 22]``.

On Windows the buffered line iterator ``for raw in sys.stdin`` can raise
``OSError: [Errno 22] Invalid argument`` on a piped stdin, which crash-looped
the gateway child (see tui_gateway_crash.log). ``main()`` now reads via
``readline()``, retries the transient Errno 22 glitch, and exits cleanly only
on true EOF ('').
"""

from __future__ import annotations

import io

import pytest

from tui_gateway import entry


class _Errno22ThenEOF:
    """stdin stub: raise Errno 22 twice, deliver one line, then EOF."""

    def __init__(self, line: str):
        self._steps = [
            OSError(22, "Invalid argument"),
            OSError(22, "Invalid argument"),
            line,
            "",  # true EOF
        ]

    def readline(self) -> str:
        step = self._steps.pop(0)
        if isinstance(step, OSError):
            raise step
        return step


def _patch_startup(monkeypatch, dispatched: list):
    # No MCP servers → skip discovery thread entirely.
    monkeypatch.setattr(entry, "read_raw_config", lambda: {}, raising=False)
    from hermes_cli import config as _cfg

    monkeypatch.setattr(_cfg, "read_raw_config", lambda: {})
    monkeypatch.setattr(entry, "_install_sidecar_publisher", lambda: None)
    monkeypatch.setattr(entry, "write_json", lambda _msg: True)
    monkeypatch.setattr(entry, "resolve_skin", lambda: "default")

    def _dispatch(req):
        dispatched.append(req)
        return None

    monkeypatch.setattr(entry, "dispatch", _dispatch)


def test_main_survives_errno22_and_exits_on_eof(monkeypatch):
    dispatched: list = []
    _patch_startup(monkeypatch, dispatched)
    monkeypatch.setattr(
        entry.sys, "stdin", _Errno22ThenEOF('{"jsonrpc":"2.0","method":"ping"}')
    )

    # Must return normally (clean EOF), NOT raise OSError.
    entry.main()

    assert len(dispatched) == 1
    assert dispatched[0]["method"] == "ping"


def test_main_reraises_non_errno22_oserror(monkeypatch):
    dispatched: list = []
    _patch_startup(monkeypatch, dispatched)

    class _Bang:
        def readline(self):
            raise OSError(9, "Bad file descriptor")

    monkeypatch.setattr(entry.sys, "stdin", _Bang())

    # A non-transient OSError is logged and breaks the loop (no infinite spin,
    # no unhandled raise out of main()).
    entry.main()
    assert dispatched == []


def test_main_clean_eof_no_input(monkeypatch):
    dispatched: list = []
    _patch_startup(monkeypatch, dispatched)
    monkeypatch.setattr(entry.sys, "stdin", io.StringIO(""))

    entry.main()
    assert dispatched == []
