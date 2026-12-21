import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

from helpers import TempState, script


class Server:
    """pv-mcp over stdio, one JSON-RPC line at a time, as Grok drives it."""

    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, script("pv-mcp")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=env)
        self.next_id = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.next_id += 1
            msg["id"] = self.next_id
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        return json.loads(self.p.stdout.readline())

    def call(self, name, args=None):
        r = self.send("tools/call", {"name": name, "arguments": args or {}})
        return r["result"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)
        self.p.stdout.close()
        self.p.stderr.close()


def fake_cli(folder, name, body):
    """A stand-in CLI that records its argv and prints `body`."""
    path = os.path.join(folder, name)
    with open(path, "w") as f:
        f.write(f"#!{sys.executable}\nimport json, sys, os\n"
                f"open(os.environ['ARGV_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                f"sys.stdout.write({body!r})\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


class Mcp(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.bin = tempfile.mkdtemp(dir=self.state.tmp.name)
        self.log = os.path.join(self.state.tmp.name, "argv.log")
        self.env = self.state.env(PATH=self.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin", ARGV_LOG=self.log)
        self.server = Server(self.env)
        init = self.server.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "grok", "version": "x"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(init["result"]["serverInfo"]["name"], "power-view")
        self.assertIn("tools", init["result"]["capabilities"])
        self.server.send("notifications/initialized", notify=True)

    def tearDown(self):
        self.server.close()
        self.state.__exit__(None, None, None)

    def argv_log(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def test_lists_tools_with_schemas(self):
        tools = self.server.send("tools/list")["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"steps", "agent_clis", "ask_agent_cli", "claude_sessions"})
        for t in tools:
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(t["description"])

    def test_ping_unknown_method_and_tool(self):
        self.assertEqual(self.server.send("ping")["result"], {})
        self.assertEqual(self.server.send("nope")["error"]["code"], -32601)
        self.assertEqual(self.server.send("tools/call", {"name": "nope", "arguments": {}})["error"]["code"], -32602)

    def test_unknown_protocol_version_gets_ours(self):
        r = self.server.send("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(r["result"]["protocolVersion"], "2025-11-25")

    def test_steps_returns_the_box(self):
        r = self.server.call("steps", {"title": "Fix it", "steps": [{"text": "Look", "status": "completed"}, {"text": "Fix", "status": "in_progress"}]})
        self.assertFalse(r["isError"])
        text = r["content"][0]["text"]
        self.assertIn("Fix it", text)
        self.assertIn("Step 2 of 2", text)
        self.assertIn("50%", text)
        bad = self.server.call("steps", {"steps": []})
        self.assertTrue(bad["isError"])

    def test_agent_clis_when_none_and_when_some(self):
        self.assertIn("No other agent CLIs found", self.server.call("agent_clis")["content"][0]["text"])
        fake_cli(self.bin, "codex", "hi")
        text = self.server.call("agent_clis")["content"][0]["text"]
        self.assertIn("codex: Codex", text)
        self.assertIn("plan, agent", text)

    def test_ask_claude_resumes_and_maps_modes(self):
        fake_cli(self.bin, "claude", json.dumps({"type": "result", "result": "Looks fine.", "session_id": "abc-123", "is_error": False,
                                                  "usage": {"input_tokens": 5, "output_tokens": 7}}))
        r = self.server.call("ask_agent_cli", {"cli": "claude", "message": "Review auth.py", "cwd": self.state.home})
        text = r["content"][0]["text"]
        self.assertFalse(r["isError"])
        self.assertIn("Looks fine.", text)
        self.assertIn("session_id: abc-123", text)
        self.assertIn("--resume", text)
        r = self.server.call("ask_agent_cli", {"cli": "claude", "message": "Now fix it", "mode": "agent", "session_id": "abc-123", "model": "opus", "cwd": self.state.home})
        self.assertIn("may have changed files", r["content"][0]["text"])
        first, second = self.argv_log()
        self.assertEqual(first, ["-p", "--output-format", "json", "--permission-mode", "plan", "Review auth.py"])
        self.assertEqual(second, ["-p", "--output-format", "json", "--permission-mode", "acceptEdits", "--model", "opus", "--resume", "abc-123", "Now fix it"])

    def test_dashes_never_become_flags(self):
        fake_cli(self.bin, "claude", json.dumps({"type": "result", "result": "ok", "session_id": "s-1"}))
        r = self.server.call("ask_agent_cli", {"cli": "claude", "message": "- list the open bugs", "cwd": self.state.home})
        self.assertFalse(r["isError"])
        self.assertEqual(self.argv_log()[0][-1], " - list the open bugs")
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "claude", "message": "Q", "model": "--dangerously-skip-permissions"})["isError"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "claude", "message": "Q", "session_id": "--x"})["isError"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "claude", "message": "Q", "model": "a b"})["isError"])
        self.assertEqual(len(self.argv_log()), 1)

    def test_ask_cursor_reads_stream_json(self):
        lines = [
            {"type": "system", "session_id": "cur-9", "model": "grok"},
            {"type": "tool_call", "subtype": "completed", "tool_call": {"readToolCall": {"args": {"path": "/x/a.ts"}}}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Plan: "}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "do X."}]}},
            {"type": "result", "subtype": "success", "usage": {"inputTokens": 3}},
        ]
        fake_cli(self.bin, "cursor-agent", "\n".join(json.dumps(x) for x in lines) + "\n")
        text = self.server.call("ask_agent_cli", {"cli": "cursor", "message": "Plan it", "cwd": self.state.home})["content"][0]["text"]
        self.assertIn("Plan: do X.", text)
        self.assertIn("It ran: Read a.ts", text)
        self.assertIn("session_id: cur-9", text)
        argv = self.argv_log()[0]
        self.assertEqual(argv[:6], ["-p", "--output-format", "stream-json", "--trust", "--workspace", self.state.home])
        self.assertEqual(argv[6:], ["--mode", "plan", "Plan it"])

    def test_ask_text_cli_and_failures(self):
        fake_cli(self.bin, "codex", "Here is the answer.\n")
        text = self.server.call("ask_agent_cli", {"cli": "codex", "message": "Q", "cwd": self.state.home})["content"][0]["text"]
        self.assertIn("Here is the answer.", text)
        self.assertNotIn("session_id", text)
        self.assertEqual(self.argv_log()[0], ["exec", "--skip-git-repo-check", "-C", self.state.home, "-s", "read-only", "Q"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "gemini", "message": "Q"})["isError"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "nonesuch", "message": "Q"})["isError"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "codex", "message": "Q", "mode": "ask"})["isError"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "codex", "message": "  "})["isError"])
        self.assertTrue(self.server.call("ask_agent_cli", {"cli": "codex", "message": "Q", "cwd": "/no/such/folder"})["isError"])

    def test_claude_sessions(self):
        self.assertIn("No Claude Code conversations", self.server.call("claude_sessions")["content"][0]["text"])
        folder = os.path.join(self.state.home, ".claude", "projects", "-home-m-proj")
        os.makedirs(folder)
        lines = [
            {"type": "user", "cwd": "/home/m/proj", "message": {"role": "user", "content": "Fix the flaky test please"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "## Summary\nI fixed the flaky test in the runner."}]}},
            {"type": "ai-title", "aiTitle": "Flaky test fix"},
        ]
        # Claude Code writes its transcripts as compact JSON, one object a line
        compact = lambda x: json.dumps(x, separators=(",", ":"))  # noqa: E731
        with open(os.path.join(folder, "1111-2222.jsonl"), "w") as f:
            f.write("\n".join(compact(x) for x in lines) + "\n")
        with open(os.path.join(folder, "never-answered.jsonl"), "w") as f:
            f.write(compact(lines[0]) + "\n")
        # A transcript with a bad escape in its cwd is still listed, without the folder
        with open(os.path.join(folder, "bad-escape.jsonl"), "w") as f:
            f.write('{"type":"user","cwd":"C:\\\\x\\q","message":{"content":"Odd folder here now"}}\n' + compact(lines[1]) + "\n")
        text = self.server.call("claude_sessions", {"count": 5})["content"][0]["text"]
        self.assertIn("Flaky test fix", text)
        self.assertIn("> Fix the flaky test please", text)
        self.assertIn("'claude' '--resume' '1111-2222'", text)
        self.assertNotIn("never-answered", text)
        self.assertIn("'claude' '--resume' 'bad-escape'", text)

    def test_a_slow_cli_doesnt_hold_up_steps(self):
        slow = os.path.join(self.bin, "codex")
        with open(slow, "w") as f:
            f.write(f"#!{sys.executable}\nimport time\ntime.sleep(3)\nprint('slow answer')\n")
        os.chmod(slow, 0o755)
        msg = lambda i, name, args: json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}})  # noqa: E731
        import time
        start = time.time()
        self.server.p.stdin.write(msg(90, "ask_agent_cli", {"cli": "codex", "message": "Q", "cwd": self.state.home}) + "\n")
        self.server.p.stdin.write(msg(91, "steps", {"steps": [{"text": "a", "status": "in_progress"}]}) + "\n")
        self.server.p.stdin.flush()
        first = json.loads(self.server.p.stdout.readline())
        self.assertEqual(first["id"], 91)
        self.assertLess(time.time() - start, 2.5)
        second = json.loads(self.server.p.stdout.readline())
        self.assertEqual(second["id"], 90)
        self.assertIn("slow answer", second["result"]["content"][0]["text"])

    def test_batch_and_garbage(self):
        self.server.p.stdin.write("not json\n")
        self.server.p.stdin.flush()
        self.assertEqual(json.loads(self.server.p.stdout.readline())["error"]["code"], -32700)
        self.server.p.stdin.write(json.dumps([{"jsonrpc": "2.0", "id": 50, "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/x"}]) + "\n")
        self.server.p.stdin.flush()
        self.assertEqual(json.loads(self.server.p.stdout.readline()), [{"jsonrpc": "2.0", "id": 50, "result": {}}])


if __name__ == "__main__":
    unittest.main()
