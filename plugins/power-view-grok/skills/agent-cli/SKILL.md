---
name: agent-cli
description: Chat with another agent CLI on this device (Claude Code, Cursor Agent, Codex, Gemini CLI, Aider, OpenCode, Amp, Goose, Qwen Code) from Grok, or hand its conversation over to you. Use when the user asks to ask, consult or hand off to one of those by name.
argument-hint: "[cli] [mode] message"
user-invocable: true
---

# Agent CLI

The power-view MCP server has two tools for this: `agent_clis` lists the agent CLIs installed here, and `ask_agent_cli` sends one a message and returns its reply.

1. If the user didn't name a CLI, call `agent_clis` and ask which one, listing what's installed. If they named one that isn't installed, say so and list what is.
2. Pick the mode from their words: `plan` or `ask` for questions, reviews and plans (read-only), `agent` only when they ask it to change files. When they don't say, use the CLI's first (safest) mode.
3. Call `ask_agent_cli` with the CLI's id and their message as they wrote it. Pass `model` only if they named one, and `cwd` only if they named a folder.
4. Show the reply in full under the CLI's name, then the tools it ran, if any. If it ran in `agent` mode, say it may have changed files and offer to show `git status`.
5. Keep the `session_id` it returns. When the user writes again to the same CLI, pass that `session_id` so it continues the same conversation. For a CLI that can't resume, put the conversation so far at the top of the message, as `User:` and `Assistant:` turns.
6. When the user wants to carry on in that CLI's own terminal, give them the "Continue it in a terminal" command from the result in a code block.

## Hand-off

When the user asks you to take over from the other CLI, read its conversation in this chat and pick up where it left off. If it ran in `agent` mode, check `git status` first so you know what it changed.
