import json
import subprocess
import sys
import unittest

from helpers import TempState, script

import pvlib


def statusline(state, payload, **env):
    p = subprocess.run([sys.executable, script("pv-statusline")], input=payload if isinstance(payload, str) else json.dumps(payload),
                       capture_output=True, text=True, env=state.env(**env), timeout=20)
    return p


FULL = {
    "session_id": "s1", "cwd": "/home/m/proj", "model": {"id": "grok-4.5", "display_name": "Grok 4.5"},
    "workspace": {"current_dir": "/home/m/proj", "branch": "main"}, "effort": {"level": "high"},
    "context_window": {"used_percentage": 85, "auto_compact_threshold_percent": 90}, "cost": {"total_cost_usd": 0.123},
    "trigger": "state",
}


class StatusLine(unittest.TestCase):
    def test_base_row_only_without_a_run(self):
        with TempState() as st:
            p = statusline(st, FULL, NO_COLOR="1")
            self.assertEqual(p.returncode, 0, p.stderr)
            lines = p.stdout.splitlines()
            self.assertEqual(len(lines), 1)
            for part in ("Grok 4.5", "effort high", "85%", "proj main", "$0.12"):
                self.assertIn(part, lines[0])

    def test_missing_fields_are_guarded(self):
        with TempState() as st:
            for payload in ("", "not json", "[]", {}, {"session_id": "nope"}, {"model": {}, "context_window": {"used_percentage": None}}):
                p = statusline(st, payload, NO_COLOR="1")
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertNotIn("None", p.stdout)
                self.assertNotIn("null", p.stdout)

    def test_live_run_fits_five_rows(self):
        with TempState() as st:
            steps = [{"text": f"Step {i}", "status": "completed" if i < 4 else ("in_progress" if i == 4 else "pending"), "startedAt": 1} for i in range(9)]
            pvlib.save_run("s1", {"title": "Big job", "steps": steps, "startedAt": 1, "endedAt": None, "isAuto": False})
            for color in ({}, {"NO_COLOR": "1"}):
                p = statusline(st, FULL, COLUMNS="80", **color)
                import re
                lines = p.stdout.splitlines()
                plain = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in lines]
                self.assertEqual(len(lines), 5)
                self.assertTrue(all(len(line) <= 1024 for line in lines))
                self.assertIn("Big job", plain[0])
                self.assertIn("Step 5 of 9", plain[0])
                self.assertIn("● Step 4", plain[2])
                self.assertIn("Grok 4.5", plain[-1])

    def test_finished_run_is_one_row(self):
        with TempState() as st:
            pvlib.save_run("s1", {"title": "Done job", "steps": [{"text": "a", "status": "completed"}], "startedAt": 0, "endedAt": 61_000, "isAuto": False})
            lines = statusline(st, FULL, NO_COLOR="1").stdout.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith("✓ Done job"))
            self.assertIn("1m 01s", lines[0])

    def test_colour_is_ansi_only(self):
        with TempState() as st:
            pvlib.save_run("s1", {"title": "T", "steps": [{"text": "a", "status": "in_progress", "startedAt": 0}], "startedAt": 0, "endedAt": None, "isAuto": False})
            out = statusline(st, FULL).stdout
            import re
            # Grok honours colour (SGR) escapes and drops every other kind
            self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", out).count("\x1b"), 0)


if __name__ == "__main__":
    unittest.main()
