"""The plugin's files checked against the rules Grok Build loads plugins by
(read from xai-org/grok-build: plugins/manifest.rs, discovery.rs,
hooks_adapter.rs, xai-grok-hooks config.rs and event.rs, the plugin-marketplace
index, and the user guide's skills and status line pages)."""
import json
import os
import re
import stat
import unittest

from helpers import BIN, ROOT

REPO = os.path.dirname(os.path.dirname(ROOT))

# Every name Grok's hook parser takes for an event (event.rs HookEventName aliases)
GROK_EVENTS = {
    "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionDenied",
    "Stop", "StopFailure", "StopCancelled", "Notification", "SubagentStart", "SubagentStop", "SubagentEnd",
    "PreCompact", "PostCompact", "SessionEnd",
}


def plugin_name_ok(name):
    # manifest.rs is_valid_plugin_name
    return 0 < len(name) <= 64 and re.fullmatch(r"[a-z0-9-]+", name) is not None and not name.startswith("-") and not name.endswith("-")


def frontmatter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, f"{path} has no frontmatter"
    fields = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        fields[k.strip()] = v.strip().strip('"')
    return fields, text[m.end():]


class Layout(unittest.TestCase):
    def test_manifest(self):
        # Grok reads plugin.json at the root first, then .grok-plugin/, then .claude-plugin/
        with open(os.path.join(ROOT, "plugin.json")) as f:
            m = json.load(f)
        self.assertTrue(plugin_name_ok(m["name"]))
        self.assertEqual(m["name"], os.path.basename(ROOT))
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertFalse(os.path.exists(os.path.join(ROOT, ".grok-plugin")))
        self.assertFalse(os.path.exists(os.path.join(ROOT, ".claude-plugin")), "Claude Code must not pick this plugin up")
        # Component paths aren't overridden, so Grok uses its conventional folders
        for key in ("skills", "commands", "agents", "hooks", "mcpServers", "lspServers"):
            self.assertNotIn(key, m)

    def test_hooks(self):
        with open(os.path.join(ROOT, "hooks", "hooks.json")) as f:
            data = json.load(f)
        self.assertIsInstance(data["hooks"], dict)
        for event, groups in data["hooks"].items():
            self.assertIn(event, GROK_EVENTS)
            for group in groups:
                self.assertNotIn("matcher", group) if event in ("Stop", "UserPromptSubmit") else None
                self.assertIsInstance(group["hooks"], list)
                for h in group["hooks"]:
                    self.assertEqual(h["type"], "command")
                    self.assertIsInstance(h["timeout"], int)
                    cmd = h["command"]
                    # Grok substitutes ${GROK_PLUGIN_ROOT} at load time and runs a command with a space through sh -c
                    self.assertIn("${GROK_PLUGIN_ROOT}", cmd)
                    target = re.search(r'"\$\{GROK_PLUGIN_ROOT\}/([^"]+)"', cmd).group(1)
                    self.assertTrue(os.path.isfile(os.path.join(ROOT, target)), target)

    def test_mcp(self):
        with open(os.path.join(ROOT, ".mcp.json")) as f:
            data = json.load(f)
        servers = data["mcpServers"]
        self.assertEqual(list(servers), ["power-view"])
        s = servers["power-view"]
        self.assertEqual(s["command"], "python3")
        self.assertEqual(len(s["args"]), 1)
        self.assertTrue(s["args"][0].startswith("${GROK_PLUGIN_ROOT}/"))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, s["args"][0].split("/", 1)[1])))

    def test_skills(self):
        names = set()
        folder = os.path.join(ROOT, "skills")
        for d in sorted(os.listdir(folder)):
            fields, body = frontmatter(os.path.join(folder, d, "SKILL.md"))
            self.assertEqual(fields["name"], d)
            self.assertRegex(d, r"^[a-z0-9][a-z0-9-]{0,62}[a-z0-9]$")
            self.assertTrue(len(fields["description"]) > 40)
            for k in ("user-invocable", "disable-model-invocation"):
                if k in fields:
                    self.assertIn(fields[k], ("true", "false"))
            self.assertTrue(body.strip())
            names.add(d)
        self.assertEqual(names, {"progress-only", "agent-cli", "claude-sessions", "status-line"})

    def test_scripts(self):
        for name in ("pv-hook", "pv-mcp", "pv-statusline"):
            path = os.path.join(BIN, name)
            with open(path) as f:
                self.assertEqual(f.readline().strip(), "#!/usr/bin/env python3")
            self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR, name)
        for name in os.listdir(BIN):
            path = os.path.join(BIN, name)
            if os.path.isfile(path) and (name.endswith(".py") or name.startswith("pv-")):
                with open(path, encoding="utf-8") as f:
                    compile(f.read(), path, "exec")

    def test_marketplace(self):
        # Grok prefers .grok-plugin/marketplace.json; Claude Code keeps reading .claude-plugin/
        with open(os.path.join(REPO, ".grok-plugin", "marketplace.json")) as f:
            mp = json.load(f)
        self.assertTrue(mp["name"] and mp["owner"]["name"])
        entry = next(p for p in mp["plugins"] if p["name"] == "power-view-grok")
        self.assertEqual(os.path.normpath(os.path.join(REPO, entry["source"]["path"])), ROOT)
        with open(os.path.join(ROOT, "plugin.json")) as f:
            self.assertEqual(entry["version"], json.load(f)["version"])
        with open(os.path.join(REPO, ".claude-plugin", "marketplace.json")) as f:
            claude = json.load(f)
        self.assertNotIn("power-view-grok", [p["name"] for p in claude["plugins"]])

    def test_status_line_snippet_matches_launcher(self):
        _, body = frontmatter(os.path.join(ROOT, "skills", "status-line", "SKILL.md"))
        self.assertIn('command = "~/.grok/power-view/statusline"', body)
        with open(os.path.join(BIN, "pv-hook")) as f:
            self.assertIn('command = "~/.grok/power-view/statusline"', f.read())


if __name__ == "__main__":
    unittest.main()
