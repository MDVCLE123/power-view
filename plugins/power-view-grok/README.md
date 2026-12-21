# power-view for Grok Build

The parts of power-view that Grok Build lets a plugin have. Grok's plugins can bring skills, slash commands, agents, hooks and MCP servers, but they can't draw panes or boxes in Grok's screen, so the panes don't come over. What does:

- **Steps box, in the status line.** While Grok works, the status line shows the task, which step it's on, a progress bar, the percent done, elapsed time, and the steps around the current one; then model, effort, context, branch and cost. It reads the plugin's `steps` tool, Grok's own `todo_write`, and, until a plan comes, each tool call as a step. Grok shows up to five status rows, so long plans fold.
- **`/progress-only`.** The Progress Only style as a skill: run it once in a conversation and Grok plans with the steps tool, skips the running commentary and ends with one detailed summary. Grok has no output styles, so it lasts for that conversation, not every one.
- **`/agent-cli`.** Ask Claude Code, Cursor Agent, Codex, Gemini CLI, Aider, OpenCode, Amp, Goose or Qwen Code from Grok, in plan, ask or agent mode, and carry on the same conversation (Claude Code and Cursor Agent resume theirs), or have Grok take over.
- **`/claude-sessions`.** Your recent Claude Code conversations, with the command to resume each. Grok's own sessions are in its built-in `/dashboard` and `/resume`.
- **`/status-line`.** Turns the status line on (see below).

## Install

```bash
grok plugin marketplace add MDVCLE123/power-view
grok plugin install power-view-grok --trust
grok plugin enable power-view-grok
```

`--trust` is what lets its hooks and MCP server run, and Grok keeps an installed plugin off until it's enabled (`grok plugin list` shows which). Then start a new session.

### Turn on the status line

Grok only takes a status line from your own `~/.grok/config.toml`, never from a plugin. At each session start the plugin keeps a launcher at `~/.grok/power-view/statusline`; point Grok at it (or run `/status-line` and Grok adds it):

```toml
[ui.status_line]
type = "command"
command = "~/.grok/power-view/statusline"
```

Restart Grok. `grok inspect` shows any problem with the section.

## What doesn't come over

| Claude Code power-view | In Grok |
| --- | --- |
| Steps box under the prompt | In the status line instead (Grok draws no plugin UI in the transcript) |
| Hidden tool-call rows | Not possible: a plugin can't change how Grok draws tool calls |
| Tools tray | Grok's own `/model`, `/plugins` (`Ctrl+L`), `/settings` and `/` menu |
| Agent CLI pane | The `/agent-cli` skill and `ask_agent_cli` tool, in the chat |
| Sessions pane | `/claude-sessions` for Claude's; Grok's `/dashboard` and `/resume` for its own |
| Agent team pane | Grok's own subagent views and `/dashboard` |
| Project files pane | No equivalent: a plugin can't add a pane |

Real panes would need a change to Grok's TUI itself (its source is Apache 2.0 at `xai-org/grok-build`, which doesn't take outside contributions), so that would mean keeping a fork.

## Needs

`python3` on the PATH (the hooks, MCP server and status line are Python, standard library only), and the other CLIs you want to ask.

## Develop

```bash
python3 -B -m unittest discover -s plugins/power-view-grok/tests
grok plugin validate plugins/power-view-grok
```

Runs are kept in `~/.grok/power-view/runs/` (set `POWER_VIEW_GROK_STATE` to move them) and dropped after a week. Set `POWER_VIEW_GROK_DEBUG=1` to see hook errors with `grok --debug`.
