# kata in Claude Code

kata skills use Cursor names. In Claude Code, read this file once per session, then map each Cursor name in a skill with the tables below. `<kata>` means the folder that holds `skills/` and `docs/`. If a Cursor field has no row, drop it and say so. Never pass a field or value the tool schema rejects.

kata is derived from pstack (see `policies/upstream.json` for the adopted upstream commit). The Kata sections at the end override the corresponding upstream defaults: review goes to `review-gate`, Arena compares designs only, subagents receive scoped context by default, and model choices come from `policies/models.json`.

## Tools

| Cursor | Claude Code |
| --- | --- |
| `Task` | `Agent` |
| `AskQuestion` | `AskUserQuestion`. In `-p` mode it is absent, so ask in plain text. |
| Open a todolist, or copy steps into the todolist tool | Use `TodoWrite` if the session offers it. Otherwise keep the list in your reply and update it at each phase. |
| Run another pstack skill (`/name` or "the **name** skill") | `Read` `<kata>/skills/<name>/SKILL.md` and follow it. The `Skill` tool refuses most kata skills. When you tell the user to type it, write `/kata:<name>`. |
| `Grep`, `Glob` | `Bash` with `rg` when the session has no `Grep` or `Glob`. |

## Subagent fields

| Cursor | Claude Code |
| --- | --- |
| `subagent_type: generalPurpose` | `subagent_type: "general-purpose"` |
| `poteto-agent`, `comment-sicko` | `kata:kata-agent`, `kata:comment-sicko` |
| The `model:` line in `kata-agent`'s file | Resolve `model` and `effort` through [Start a delegate](workflow.md#start-a-delegate). Omit only arguments that still inherit when spawning `kata:kata-agent`. |
| `readonly: true` | `subagent_type: "Explore"`. It keeps `Bash`, so the brief also says "do not edit files", and you check `git status` afterward. |
| `readonly: false` | `general-purpose`. It keeps the session's MCP servers. |
| `environment: "cloud"` | `isolation: "worktree"`. Name the branch or commit the worker checks out. |
| `environment: "local"` | Omit. |
| `cloud_base_branch: <b>` | Tell the worker to check out `<b>` first. |
| `run_in_background: true` | Omit. Subagents run in the background by default and notify you when they finish. |
| `resume` | Spawn a new agent and paste the earlier result into its brief. |
| `file_attachments` | List the paths in the brief. |

## Models

| Cursor | Claude Code |
| --- | --- |
| `claude-<family>-<version>-<effort>[-fast]`, such as `claude-opus-5-5-xhigh` | `model: "opus"` and `effort: "xhigh"`. `model` takes only `opus`, `sonnet`, `haiku`, `fable`. Drop `-fast`. |
| A `gemini-*` or other non-Claude slug | Report the model as unsupported on Claude Code. |
| `auto` or `inherit-parent` | Omit `model`. |
| The `pstack-models.mdc` rule, `~/.cursor/rules/pstack-models.mdc` | `~/.claude/rules/kata-models.md`. Claude Code loads it into every new session, so its role lines are already in context. If they are not, read the file. If the file or the role's line is missing, use the role in `policies/models.json` (inherit when unset). |
| A role value `<model> <effort>`, such as `opus high` | `model: "opus"` and `effort: "high"`. |

## setup-kata

Read and write the role override in `~/.claude/rules/kata-models.md`. Follow the installed `setup-kata` skill. The file may contain a JSON profile block and older per-playbook role lines. The JSON entry takes precedence for the same role. Leave an unrelated older choice intact.

## Paths

| Cursor | Claude Code |
| --- | --- |
| `.cursor/skills/`, `~/.cursor/skills/` | `.claude/skills/`, `~/.claude/skills/` |
| `~/.cursor/plugins/`, `.cursor-plugin/plugin.json` | `~/.claude/plugins/`, `.claude-plugin/plugin.json` |
| `.cursor/rules/*.mdc`, always-applied rules | `CLAUDE.md`, or `AGENTS.md` when no `CLAUDE.md` exists. Claude Code never reads `.mdc` files. The model rule is the exception. See Models. |
| `https://github.com/cursor/plugins/blob/main/pstack/<path>` | `<kata>/<path>` when that file exists. The plugin ships the skills, `docs/guide/`, and `README.md`. Read the local copy and never fetch it. Give the user the URL when they need a link. |
| Transcripts in `~/.cursor/projects/<slug>/agent-transcripts/` | `~/.claude/projects/<slug>/<session>.jsonl`. The slug is the workspace path with each `/` and `.` changed to `-`, so `/Users/you/proj` is `-Users-you-proj`. The newest `.jsonl` directly in that folder is the current session. Its `<session>/subagents/` folder holds subagent transcripts. Read only this workspace's folder. |

## Cursor-only features

Claude Code has no Cursor Automations, Bugbot, Cursor cloud agents, or built-in PR tool. When a step needs one, put one line in your reply, `Skipped in Claude Code: <step>. <reason>.`, then go on to the next step. Do not stop, ask, or retry. When a later step needs what the skipped step made, such as a URL or a key, leave a placeholder and name it in the line.

| Cursor | Claude Code |
| --- | --- |
| Cursor Automations: routines, `update_state` routine calls, `api2.cursor.sh/automations` webhooks, routine wakes, and `SendToUser` secret requests | Skip with the line. |
| Bugbot | Bugbot comments on a GitHub PR are ordinary review threads, so triage them with the forge command that the step gives. Skip a step that starts, waits for, or configures Bugbot when the PR has no Bugbot check or comment. |
| Cursor cloud agents | `environment: "cloud"` maps to a worktree, as in Subagent fields. Skip a step that needs the cloud agent itself, such as its dashboard status or its own machine. |
| A built-in PR tool | Use the forge command that the step gives, such as `gh pr create`. That is not a skip, so write no line. |

## Kata: review goes to review-gate

Code review in kata is the dotfiles `review-gate` skill, not an adversarial multi-model panel. `review-gate` splits Spec (does the change match the frozen request and acceptance criteria) from Correctness (is it right, including design premises), and the coordinator decides each finding on its evidence.

- Locate it through the skill catalog first. Fallbacks: `~/.claude/skills/review-gate/SKILL.md` in a dotfiles deployment. kata does not copy `review-gate` into the plugin.
- Pass the frozen spec and acceptance criteria (see Spec below), the full diff plus untracked file bodies, and the verification evidence. A blocking finding is fixed and rechecked by the lane that raised it.
- If `review-gate` is unavailable, the review is not passed. Report that. Never fall back to an adversarial panel, and never report an unreviewed change as success.
- Design and plan questions are settled by the normal design discussion (architect, prototypes, spec confirmation), not by routing them into `review-gate` or any adversarial review.

## Kata: Arena compares designs only

Arena stays, for design comparison only: architecture, API and interface shape, module boundaries, or competing technical options where independent proposals pay for themselves. The default is two candidates, one per harness when both are available (see `policies/models.json`). The parent reads every proposal, picks on stated criteria, and may graft the best parts into one design.

Never use Arena to race the same implementation task, compete finished implementations, compete reviews, or hunt defects adversarially, and do not start it mechanically on small changes. Candidates produce a design artifact (types, signatures, boundaries, rationale, plus a limited prototype only when a design question needs one), never a full implementation. Cloning or grafting code between candidates is grafting of design decisions by the parent, by hand.

## Kata delegation

Use [the shared workflow](workflow.md#start-a-delegate) for roles, model and effort, context modes, and brief contents. Use the native `Agent` tool with `subagent_type: "kata:kata-agent"`. Use `isolation: "worktree"` for concurrent writes and `run_in_background: true` where the tool supports it. Wait for the tool's completion notification before reading its result. Keep this role when omitting inherited model or effort arguments.

For a delegate assigned to Codex, open the installed `agent-delegation` skill and use its `references/to-codex.md` procedure. Use the review-gate procedure for review; its coordinator chooses and runs the review lanes.

Use [the shared principle settings](workflow.md#resolve-a-principle) and [code review procedure](workflow.md#review-a-finished-change) from any direct kata skill invocation.

## Monitoring

Use Claude Code's native `/loop` when it is available in the current session. For a known event, prefer the CLI's existing watcher, such as `gh run watch`, in a monitored background command. When `/loop` is unavailable, wait in the current run with the watcher or recheck the predicate there. Keep the exit predicate and report the event or final check that satisfies it.

## Authoring a skill

Use the installed skill-authoring skill when available. Otherwise follow the existing project layout for Agent Skills. Write a folder with a `SKILL.md`, a YAML `name` matching the folder and a `description` that states when to use it. Use references for supporting material, resolve links, and test the described task in the target CLI. Follow the project's existing validation, permission and review rules.

## Measurement

Follow [Record the run](workflow.md#record-the-run) for task, delegate, review, and completion events. The CLI hooks collect available session data. Use the kata usage tool to inspect results without making a model request.
