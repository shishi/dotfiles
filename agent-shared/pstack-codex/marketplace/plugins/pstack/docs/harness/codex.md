# pstack in Codex

pstack skills use Cursor names. In Codex, read this file once per session, then map each Cursor name in a skill with the tables below. `<pstack>` means the folder that holds `skills/` and `docs/`. If a Cursor field has no row, drop it and say so. Never pass a field or value the tool schema rejects.

This file follows the layout of [the Claude Code adapter](https://github.com/cursor/plugins/blob/main/pstack/docs/harness/claude-code.md). It is written for Codex and kept in the dotfiles repository, not upstream.

## Tools

| Cursor | Codex |
| --- | --- |
| `Task` | `spawn_agent`. It returns at once. Call `wait_agent` when you need the result, and the agent's final answer arrives when it finishes. |
| `AskQuestion` | `request_user_input` in Plan mode, or `request_user_input_async` when the session offers it. Otherwise ask in plain text. |
| Open a todolist, or copy steps into the todolist tool | Use `update_plan` if the session offers it. Otherwise keep the list in your reply and update it at each phase. |
| Run another pstack skill (`/name` or "the **name** skill") | Read `<pstack>/skills/<name>/SKILL.md` and follow it. Most pstack skills are hidden from implicit invocation, so do not wait for one to load by itself. When you tell the user to type it, write `$pstack:<name>`. |
| `Grep`, `Glob` | `rg` in the shell. |

## Subagent fields

Pass `fork_turns: "none"` on every `spawn_agent` call for a pstack brief, so the brief alone carries the task. Give each agent a `task_name` of lowercase letters, digits, and underscores.

| Cursor | Codex |
| --- | --- |
| `subagent_type: generalPurpose` | Omit `agent_type`. |
| `poteto-agent`, `comment-sicko` | `agent_type: "poteto-agent"`, `agent_type: "comment-sicko"`. |
| The `model:` line in `poteto-agent`'s file | It holds a Cursor slug. Pass `model` and `reasoning_effort` on every `spawn_agent` call that uses `poteto-agent`, mapped with the Models table, so that slug never reaches the API. |
| `readonly: true` | `agent_type: "explorer"`. The brief also says "do not edit files", and you check `git status` afterward. |
| `readonly: false` | Omit `agent_type`, or keep the role the step names. |
| `environment: "cloud"` | Tell the worker to create its own `git worktree` on the branch or commit it checks out, and to work only there. |
| `environment: "local"` | Omit. |
| `cloud_base_branch: <b>` | Tell the worker to check out `<b>` first. |
| `run_in_background: true` | Omit. `spawn_agent` already runs the agent in the background. |
| `resume` | `followup_task` to the agent while it is still live. Otherwise spawn a new agent and paste the earlier result into its brief. |
| `file_attachments` | List the paths in the brief. |

## Models

Resolve a model family to the current model name with `~/.agent-shared/bin/codex-model <family>`, such as `~/.agent-shared/bin/codex-model astra`, at each spawn. Never write a versioned name from memory.

| Cursor | Codex |
| --- | --- |
| `claude-<family>-<version>-<effort>[-fast]`, such as `claude-opus-5-5-xhigh` | `opus` and `fable` are `astra`, `sonnet` is `sol`, `haiku` is `luna`. Pass the resolved `model` and `reasoning_effort: "<effort>"`. Drop `-fast`. |
| `gpt-<version>-<family>[-<effort>]` | The resolved `model` for `<family>`, with `reasoning_effort: "<effort>"` when the slug names one. |
| A `grok-*`, `gemini-*`, or other non-OpenAI slug | Omit `model` so the agent runs on the session model, and say so. |
| `auto` or `inherit-parent` | Omit `model`. |
| The `pstack-models.mdc` rule, `~/.cursor/rules/pstack-models.mdc` | `~/.codex/pstack-models.md`. Codex does not load it on its own, so read it before you pick a model for a role. If the file or the role's line is missing, use the skill's default slug. |
| A role value `<family> <effort>`, such as `astra high` | The resolved `model` for `<family>` and `reasoning_effort: "<effort>"`. |

## setup-pstack

Follow `setup-pstack` with these changes:

- Detect. The detected models are the families in the model list of the `spawn_agent` description, each with an effort from its reasoning efforts. Write a model as `<family> <effort>`, such as `astra xhigh`. The effort is the last token, so the budget step works as written.
- Defaults. Map each default slug with the rows above: `claude-opus-5-5-xhigh-fast` is `astra xhigh`, `claude-opus-5-5-high-fast` is `astra high`, `claude-fable-5-2-high` is `astra high`, and `gemini-4-neon-xhigh` is `inherit-parent`.
- Write. Write `~/.codex/pstack-models.md` with no frontmatter, then the comment lines, the `# budget` line, and one line per role from step 5. Overwrite the whole file. Never put the role lines in `AGENTS.md`.

## Paths

| Cursor | Codex |
| --- | --- |
| `.cursor/skills/`, `~/.cursor/skills/` | `.agents/skills/`, `~/.agents/skills/` |
| `~/.cursor/plugins/`, `.cursor-plugin/plugin.json` | `~/.codex/plugins/cache/`, `.codex-plugin/plugin.json` |
| `.cursor/rules/*.mdc`, always-applied rules | `AGENTS.md`. Codex never reads `.mdc` files. The model rule is the exception. See Models. |
| `https://github.com/cursor/plugins/blob/main/pstack/<path>` | `<pstack>/<path>` when that file exists. The plugin ships the skills, `docs/guide/`, and `README.md`. Read the local copy and never fetch it. Give the user the URL when they need a link. |
| Transcripts in `~/.cursor/projects/<slug>/agent-transcripts/` | `~/.codex/sessions/<yyyy>/<mm>/<dd>/rollout-*.jsonl`. Each rollout records its working directory, so read only rollouts for this workspace. The newest one is the current session, and each subagent writes its own rollout. |

## Cursor-only features

Codex has no Cursor Automations, Bugbot, Cursor cloud agents, or built-in PR tool. When a step needs one, put one line in your reply, `Skipped in Codex: <step>. <reason>.`, then go on to the next step. Do not stop, ask, or retry. When a later step needs what the skipped step made, such as a URL or a key, leave a placeholder and name it in the line.

| Cursor | Codex |
| --- | --- |
| Cursor Automations: routines, `update_state` routine calls, `api2.cursor.sh/automations` webhooks, routine wakes, and `SendToUser` secret requests | Skip with the line. |
| Bugbot | Bugbot comments on a GitHub PR are ordinary review threads, so triage them with the forge command that the step gives. Skip a step that starts, waits for, or configures Bugbot when the PR has no Bugbot check or comment. |
| Cursor cloud agents | `environment: "cloud"` maps to a worktree, as in Subagent fields. Skip a step that needs the cloud agent itself, such as its dashboard status or its own machine. |
| A built-in PR tool | Use the forge command that the step gives, such as `gh pr create`. That is not a skip, so write no line. |
