import json
import os
import subprocess
import sys
import unittest

from helpers import ROOT, TempState, grok_event, run_hook, script

import pvlib


class Hooks(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()

    def tearDown(self):
        self.state.__exit__(None, None, None)

    def hook(self, payload, **env):
        p = run_hook(self.state, payload, **env)
        self.assertEqual(p.returncode, 0, p.stderr)
        # Every event is observe-only: nothing on stdout, so nothing is blocked or changed
        self.assertEqual(p.stdout, "")
        return p

    def run_of(self, session="s1"):
        return pvlib.load_run(session)

    def test_prompt_then_auto_steps_then_stop(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Fix the login bug\nand more"))
        run = self.run_of()
        self.assertEqual(run["title"], "Fix the login bug")
        self.assertTrue(run["isAuto"])
        self.hook(grok_event("PreToolUse", toolName="read_file", toolUseId="1", toolInput={"path": "/a/auth.py"}, toolInputTruncated=False))
        self.hook(grok_event("PreToolUse", toolName="run_terminal_command", toolUseId="2", toolInput={"command": "pytest -q"}, toolInputTruncated=False))
        run = self.run_of()
        self.assertEqual([(s["text"], s["status"]) for s in run["steps"]], [("Read auth.py", "completed"), ("Run pytest -q", "in_progress")])
        self.hook(grok_event("Stop", reason="end_turn", stopHookActive=False, lastAssistantMessage="done"))
        run = self.run_of()
        self.assertIsNotNone(run["endedAt"])
        self.assertEqual(run["steps"][-1]["status"], "completed")
        ended = run["endedAt"]
        # The extra observe-only Stop at session end leaves the run as it was
        self.hook(grok_event("Stop", reason="session_end", stopHookActive=False))
        self.assertEqual(self.run_of()["endedAt"], ended)

    def test_steps_tool_sets_the_plan(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Do it"))
        steps = {"title": "Ship the fix", "steps": [{"text": "Read code", "status": "completed"}, {"text": "Edit code", "status": "in_progress"}]}
        self.hook(grok_event("PostToolUse", toolName="power-view__steps", toolUseId="1", toolInput=steps, toolResult={"content": []},
                             toolInputTruncated=False, toolResultTruncated=False, isBackgrounded=False))
        run = self.run_of()
        self.assertEqual(run["title"], "Ship the fix")
        self.assertFalse(run["isAuto"])
        self.assertEqual([s["status"] for s in run["steps"]], ["completed", "in_progress"])
        # Once there's a plan, tool calls no longer add steps
        self.hook(grok_event("PreToolUse", toolName="read_file", toolInput={"path": "x"}))
        self.assertEqual(len(self.run_of()["steps"]), 2)
        # The steps tool's own call never shows as a step
        self.hook(grok_event("PreToolUse", toolName="power-view__steps", toolInput=steps))
        self.assertEqual(len(self.run_of()["steps"]), 2)
        # And todo_write doesn't override the steps tool's plan
        self.hook(grok_event("PostToolUse", toolName="todo_write", toolInput={"merge": False, "todos": [{"id": "1", "content": "Other", "status": "pending"}]}))
        self.assertEqual(self.run_of()["steps"][0]["text"], "Read code")

    def test_steps_plan_wins_even_after_an_earlier_todo_write(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Do it"))
        self.hook(grok_event("PostToolUse", toolName="todo_write", toolInput={"merge": False, "todos": [{"id": "1", "content": "Todo one", "status": "pending"}]}))
        plan = {"title": "Plan", "steps": [{"text": f"Step {i}", "status": "pending"} for i in range(5)]}
        self.hook(grok_event("PostToolUse", toolName="power-view__steps", toolInput=plan))
        self.hook(grok_event("PostToolUse", toolName="todo_write", toolInput={"merge": True, "todos": [{"id": "1", "status": "completed"}]}))
        self.assertEqual([s["text"] for s in self.run_of()["steps"]], [f"Step {i}" for i in range(5)])
        # The next prompt starts fresh, and todo_write feeds it again
        self.hook(grok_event("UserPromptSubmit", prompt="Again"))
        self.hook(grok_event("PostToolUse", toolName="todo_write", toolInput={"merge": False, "todos": [{"id": "1", "content": "New", "status": "pending"}]}))
        self.assertEqual([s["text"] for s in self.run_of()["steps"]], ["New"])

    def test_failed_tool_call_changes_nothing(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Do it"))
        self.hook(grok_event("PostToolUseFailure", toolName="todo_write", toolInput={"merge": False, "todos": [{"id": "1", "content": "X", "status": "pending"}]}))
        self.assertEqual(self.run_of()["steps"], [])

    def test_todo_write_feeds_the_box(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Do it"))
        self.hook(grok_event("PreToolUse", toolName="todo_write", toolInput={}))
        self.assertEqual(self.run_of()["steps"], [])
        self.hook(grok_event("PostToolUse", toolName="todo_write", toolInput={"merge": False, "todos": [
            {"id": "a", "content": "Plan", "status": "in_progress"}, {"id": "b", "content": "Build", "status": "pending"}]}))
        self.hook(grok_event("PostToolUse", toolName="todo_write", toolInput={"merge": True, "todos": [{"id": "a", "status": "completed"}, {"id": "b", "status": "in_progress"}]}))
        run = self.run_of()
        self.assertEqual([(s["text"], s["status"]) for s in run["steps"]], [("Plan", "completed"), ("Build", "in_progress")])

    def test_subagent_events_are_ignored(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Do it"))
        self.hook(grok_event("PreToolUse", toolName="read_file", toolInput={"path": "x"}, subagentType="explore"))
        self.hook(grok_event("Stop", reason="end_turn", stopHookActive=False, subagentType="explore"))
        run = self.run_of()
        self.assertEqual(run["steps"], [])
        self.assertIsNone(run["endedAt"])

    def test_cancel_and_failure_end_the_run(self):
        for event, extra in (("StopCancelled", {"reason": "user_interrupt", "cancelledBy": "user"}), ("StopFailure", {"error": "rate_limit"})):
            self.hook(grok_event("UserPromptSubmit", prompt="x"))
            self.hook(grok_event(event, **extra))
            self.assertIsNotNone(self.run_of()["endedAt"], event)

    def test_tool_call_before_any_prompt_does_nothing(self):
        self.hook(grok_event("PreToolUse", session="fresh", toolName="read_file", toolInput={"path": "x"}))
        self.assertIsNone(self.run_of("fresh"))

    def test_only_snake_event_name(self):
        payload = grok_event("UserPromptSubmit", prompt="Snake only")
        del payload["hook_event_name"]
        self.hook(payload)
        self.assertEqual(self.run_of()["title"], "Snake only")

    def test_bad_input_is_harmless(self):
        for raw in ("", "not json", "[1,2]", json.dumps({"hook_event_name": "Mystery", "sessionId": "s1"})):
            self.hook(raw)
        self.assertIsNone(self.run_of())

    def test_sessions_kept_apart(self):
        self.hook(grok_event("UserPromptSubmit", session="a", prompt="First"))
        self.hook(grok_event("UserPromptSubmit", session="b/../../evil", prompt="Second"))
        self.assertEqual(self.run_of("a")["title"], "First")
        self.assertEqual(self.run_of("b/../../evil")["title"], "Second")
        self.assertTrue(all(n.endswith((".json", ".lock")) for n in os.listdir(os.path.join(self.state.dir, "runs"))))

    def test_session_start_writes_a_launcher_that_runs_the_status_line(self):
        self.hook(grok_event("SessionStart", source="startup"))
        launcher = os.path.join(self.state.dir, "statusline")
        self.assertTrue(os.access(launcher, os.X_OK))
        with open(launcher) as f:
            self.assertIn(script("pv-statusline"), f.read())
        self.hook(grok_event("UserPromptSubmit", session="live", prompt="Show me"))
        p = subprocess.run([launcher], input=json.dumps({"session_id": "live", "model": {"display_name": "Grok 4.5"}}),
                           capture_output=True, text=True, env=self.state.env(NO_COLOR="1"), timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertIn("Show me", lines[0])
        self.assertIn("Grok 4.5", lines[-1])

    def test_week_old_runs_are_dropped(self):
        self.hook(grok_event("UserPromptSubmit", session="old", prompt="x"))
        path = pvlib.run_path("old")
        os.utime(path, (0, 0))
        self.hook(grok_event("SessionStart", source="startup"))
        self.assertFalse(os.path.exists(path))

    def test_parallel_calls_keep_every_step(self):
        self.hook(grok_event("UserPromptSubmit", prompt="Lots"))
        procs = []
        for i in range(8):
            raw = json.dumps(grok_event("PreToolUse", toolName="read_file", toolInput={"path": f"f{i}.py"}))
            procs.append(subprocess.Popen([sys.executable, script("pv-hook")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True, env=self.state.env()))
            procs[-1].stdin.write(raw)
            procs[-1].stdin.close()
        for p in procs:
            out, _ = p.communicate(timeout=20)
            self.assertEqual((p.returncode, out), (0, ""))
        self.assertEqual(len(self.run_of()["steps"]), 8)

    def test_hook_is_quick(self):
        import time
        self.hook(grok_event("UserPromptSubmit", prompt="Speed"))
        start = time.time()
        self.hook(grok_event("PreToolUse", toolName="read_file", toolInput={"path": "x"}))
        # Grok's PreToolUse default timeout is 5 seconds; stay far under it
        self.assertLess(time.time() - start, 2)


if __name__ == "__main__":
    unittest.main()
