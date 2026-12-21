import sys
sys.dont_write_bytecode = True
"""Shared bits for the tests: paths, a temp state dir, running the scripts."""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin")
sys.path.insert(0, BIN)


def script(name):
    return os.path.join(BIN, name)


class TempState:
    """A fresh POWER_VIEW_GROK_STATE (and HOME) for one test."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "state")
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.old = {k: os.environ.get(k) for k in ("POWER_VIEW_GROK_STATE",)}
        os.environ["POWER_VIEW_GROK_STATE"] = self.dir
        return self

    def env(self, **extra):
        env = {**os.environ, "POWER_VIEW_GROK_STATE": self.dir, "HOME": self.home, "GROK_PLUGIN_ROOT": ROOT}
        env.update(extra)
        return env

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()
        return False


def run_hook(state, payload, **env):
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, script("pv-hook")], input=raw, capture_output=True, text=True,
                          env=state.env(**env), timeout=20)


def grok_event(event_pascal, session="s1", **fields):
    """An event as Grok sends it: both name keys, the common fields, then the event's own."""
    snake = "".join("_" + c.lower() if c.isupper() else c for c in event_pascal).lstrip("_")
    base = {"hookEventName": snake, "hook_event_name": event_pascal, "sessionId": session,
            "cwd": "/tmp/p", "workspaceRoot": "/tmp/p", "timestamp": "2026-12-20T12:00:00Z", "permissionMode": "default"}
    base.update(fields)
    return base
