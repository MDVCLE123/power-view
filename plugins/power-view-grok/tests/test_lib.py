import unittest

import helpers  # noqa: F401
import pvlib


class TextHelpers(unittest.TestCase):
    def test_format_elapsed_matches_claude_plugin(self):
        self.assertEqual(pvlib.format_elapsed(0), "0s")
        self.assertEqual(pvlib.format_elapsed(59_999), "59s")
        self.assertEqual(pvlib.format_elapsed(61_000), "1m 01s")
        self.assertEqual(pvlib.format_elapsed(3_600_000 + 5 * 60_000), "1h 05m")
        self.assertEqual(pvlib.format_elapsed(-5), "0s")

    def test_truncate(self):
        self.assertEqual(pvlib.truncate("hello", 10), "hello")
        self.assertEqual(pvlib.truncate("hello world", 6), "hello…")
        self.assertEqual(pvlib.truncate("x", 0), "")

    def test_describe_grok_tools(self):
        d = pvlib.describe_call
        self.assertEqual(d("read_file", {"path": "/a/b/c.py"}), "Read c.py")
        self.assertEqual(d("search_replace", {"file_path": "src/x.rs", "old_string": "a", "new_string": "b"}), "Edit x.rs")
        self.assertEqual(d("run_terminal_command", {"command": "npm test\nmore"}), "Run npm test")
        self.assertEqual(d("run_terminal_cmd", {"command": "ls", "description": "List the repo"}), "List the repo")
        self.assertEqual(d("grep", {"pattern": "TODO"}), "Search for TODO")
        self.assertEqual(d("list_dir", {"target_directory": "/x/src"}), "List src")
        self.assertEqual(d("web_search", {"query": "rust"}), "Search the web for rust")
        self.assertEqual(d("web_fetch", {"url": "https://x"}), "Read a web page")
        self.assertEqual(d("spawn_subagent", {}), "Start a helper agent")
        self.assertEqual(d("linear__save_issue", {"query": "bug"}), "linear save issue: bug")
        self.assertEqual(d("mystery", None), "Run mystery")

    def test_tool_kinds(self):
        for name in ("power-view__steps", "plugin-power-view-grok-power-view__steps", "power_view__steps", "mcp__power-view__steps", "steps"):
            self.assertTrue(pvlib.is_steps_tool(name), name)
        self.assertFalse(pvlib.is_steps_tool("other__steps"))
        self.assertTrue(pvlib.is_todo_tool("todo_write"))
        self.assertTrue(pvlib.is_quiet("todo_write"))
        self.assertFalse(pvlib.is_quiet("read_file"))


class Runs(unittest.TestCase):
    def test_set_steps_keeps_timings(self):
        run = pvlib.new_run("T", 1000)
        run = pvlib.set_steps(run, [{"text": "A", "status": "in_progress"}, {"text": "B", "status": "pending"}], "Task", 2000)
        self.assertEqual(run["title"], "Task")
        self.assertFalse(run["isAuto"])
        self.assertEqual(run["steps"][0]["startedAt"], 2000)
        self.assertNotIn("startedAt", run["steps"][1])
        run = pvlib.set_steps(run, [{"text": "A", "status": "completed"}, {"text": "B", "status": "in_progress"}], None, 5000)
        self.assertEqual(run["title"], "Task")
        self.assertEqual(run["steps"][0]["startedAt"], 2000)
        self.assertEqual(run["steps"][0]["endedAt"], 5000)
        self.assertEqual(run["steps"][1]["startedAt"], 5000)

    def test_new_step_in_front_doesnt_take_old_timings(self):
        run = pvlib.set_steps(pvlib.new_run("T", 0), [{"text": "A", "status": "completed"}], "T", 100)
        run = pvlib.set_steps(run, [{"text": "B", "status": "in_progress"}, {"text": "A", "status": "completed"}], None, 900)
        self.assertEqual(run["steps"][0]["startedAt"], 900)
        self.assertEqual(run["steps"][1]["endedAt"], 100)
        # A reworded step in the same place keeps its start
        run = pvlib.set_steps(run, [{"text": "B, reworded", "status": "in_progress"}, {"text": "A", "status": "completed"}], None, 2000)
        self.assertEqual(run["steps"][0]["startedAt"], 900)

    def test_prune_keeps_live_locks(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.environ["POWER_VIEW_GROK_STATE"] = d
            try:
                pvlib.save_run("live", {"title": "x"})
                pvlib.save_run("stale", {"title": "y"})
                for sid in ("live", "stale"):
                    with pvlib.SessionLock(sid):
                        pass
                    os.utime(pvlib.run_path(sid) + ".lock", (0, 0))
                os.utime(pvlib.run_path("stale"), (0, 0))
                self.assertEqual(pvlib.prune_runs(), 1)
                self.assertTrue(os.path.exists(pvlib.run_path("live") + ".lock"))
                self.assertTrue(os.path.exists(pvlib.run_path("live")))
                self.assertFalse(os.path.exists(pvlib.run_path("stale") + ".lock"))
                self.assertFalse(os.path.exists(pvlib.run_path("stale")))
            finally:
                del os.environ["POWER_VIEW_GROK_STATE"]

    def test_auto_steps(self):
        run = pvlib.new_run("T", 0)
        run = pvlib.add_auto_step(run, "Read a", 1)
        run = pvlib.add_auto_step(run, "Read a", 2)
        self.assertEqual(len(run["steps"]), 1)
        run = pvlib.add_auto_step(run, "Edit b", 3)
        self.assertEqual([s["status"] for s in run["steps"]], ["completed", "in_progress"])
        run = pvlib.end_run(run, 9)
        self.assertEqual([s["status"] for s in run["steps"]], ["completed", "completed"])
        self.assertEqual(run["endedAt"], 9)
        self.assertIs(pvlib.add_auto_step(run, "late", 10), run)

    def test_planned_steps_stay_as_sent_at_end(self):
        run = pvlib.set_steps(pvlib.new_run("T", 0), [{"text": "A", "status": "in_progress"}], "T", 0)
        run = pvlib.end_run(run, 5)
        self.assertEqual(run["steps"][0]["status"], "in_progress")

    def test_parse_steps_input(self):
        title, items = pvlib.parse_steps_input({"title": "X", "steps": [{"text": "a\nb", "status": "completed"}, "plain", {"content": "c", "status": "weird"}, 5, {"text": ""}]})
        self.assertEqual(title, "X")
        self.assertEqual(items, [{"text": "a", "status": "completed"}, {"text": "plain", "status": "pending"}, {"text": "c", "status": "pending"}])

    def test_todo_merge(self):
        run = pvlib.apply_todos(None, {"merge": False, "todos": [{"id": "1", "content": "One", "status": "in_progress"}, {"id": "2", "content": "Two", "status": "pending"}]}, 10)
        self.assertEqual([s["text"] for s in run["steps"]], ["One", "Two"])
        run = pvlib.apply_todos(run, {"merge": True, "todos": [{"id": "1", "status": "completed"}, {"id": "2", "status": "in_progress"}]}, 20)
        self.assertEqual([s["status"] for s in run["steps"]], ["completed", "in_progress"])
        run = pvlib.apply_todos(run, {"merge": True, "todos": [{"id": "2", "status": "cancelled"}, {"id": "3", "content": "Three", "status": "pending"}]}, 30)
        self.assertEqual([s["text"] for s in run["steps"]], ["One", "Three"])
        run = pvlib.apply_todos(run, {"merge": False, "todos": [{"id": "9", "content": "Fresh", "status": "pending"}]}, 40)
        self.assertEqual([s["text"] for s in run["steps"]], ["Fresh"])


class Drawing(unittest.TestCase):
    def run_of(self, statuses, auto=False, ended=None):
        steps = [{"text": f"Step {i}", "status": s, "startedAt": 0} for i, s in enumerate(statuses)]
        return {"title": "Fix the login bug", "steps": steps, "startedAt": 0, "endedAt": ended, "isAuto": auto}

    def test_header_plain(self):
        head = pvlib.render_header(self.run_of(["completed", "in_progress", "pending", "pending"]), 72_000, 100, color=False)
        self.assertIn("Fix the login bug", head)
        self.assertIn("Step 2 of 4", head)
        self.assertIn("25%", head)
        self.assertIn("1m 12s", head)

    def test_auto_header_has_no_percent(self):
        head = pvlib.render_header(self.run_of(["completed", "in_progress"], auto=True), 1000, 100, color=False)
        self.assertIn("Step 2", head)
        self.assertNotIn("%", head)

    def test_finished_is_one_line(self):
        lines = pvlib.render_status(self.run_of(["completed", "completed"], ended=5000), 9000, 100, color=False)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("✓"))
        self.assertIn("100%", lines[0])
        self.assertIn("5s", lines[0])

    def test_rows_fold_around_active(self):
        run = self.run_of(["completed"] * 5 + ["in_progress"] + ["pending"] * 4)
        lines = pvlib.render_status(run, 1000, 100, max_step_rows=3, color=False)
        self.assertEqual(len(lines), 4)
        self.assertIn("Step 4", lines[1])
        self.assertIn("(4 earlier done)", lines[1])
        self.assertIn("● Step 5", lines[2])
        self.assertIn("Step 6", lines[3])
        self.assertIn("Next", lines[3])
        self.assertIn("+3 more", lines[3])

    def test_blocked(self):
        lines = pvlib.render_status(self.run_of(["completed", "blocked"]), 1000, 100, color=False)
        self.assertIn("✗ Step 1  Blocked", lines[-1])

    def test_color_lines_fit_grok_limit(self):
        run = self.run_of(["completed", "in_progress", "pending"])
        run["title"] = "A very long title " * 10
        for width in (40, 120, 300):
            for line in pvlib.render_status(run, 1000, width, color=True):
                self.assertLessEqual(len(line), 1024)

    def test_box(self):
        box = pvlib.render_box(self.run_of(["completed", "in_progress", "pending"]), 3000, 60)
        rows = box.split("\n")
        self.assertTrue(rows[0].startswith("╭") and rows[-1].startswith("╰"))
        self.assertEqual(len({len(r) for r in rows}), 1)
        self.assertIn("Step 2 of 3", box)
        self.assertIn("✓ Step 0", box)


if __name__ == "__main__":
    unittest.main()
