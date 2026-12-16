# kata in Codex

kata skills use Cursor names. In Codex, read this file once per session, then map each Cursor name in a skill with the tables below. `<kata>` means the folder that holds `skills/` and `docs/`. If a Cursor field has no row, drop it and say so. Never pass a field or value the tool schema rejects.

This file follows the layout of the Claude Code adapter. kata is derived from pstack (see `policies/upstream.json` for the adopted upstream commit). The Kata sections at the end override the corresponding upstream defaults: review goes to `review-gate`, Arena compares designs only, subagents receive scoped context by default, and model choices come from `policies/models.json`.

## Tools

| Cursor | Codex |
| --- | --- |
| `Task` | `spawn_agent`. It returns at once. Call `wait_agent` when you need the result, and the agent's final answer arrives when it finishes. |
| `AskQuestion` | `request_user_input` in Plan mode, or `request_user_input_async` when the session offers it. Otherwise ask in plain text. |
| Open a todolist, or copy steps into the todolist tool | Use `update_plan` if the session offers it. Otherwise keep the list in your reply and update it at each phase. |
| Run another pstack skill (`/name` or "the **name** skill") | Read `<kata>/skills/<name>/SKILL.md` and follow it. Most kata skills are hidden from implicit invocation, so do not wait for one to load by itself. When you tell the user to type it, write `$kata:<name>`. |
| `Grep`, `Glob` | `rg` in the shell. |

## Subagent fields

Pass `fork_turns: "none"` on every `spawn_agent` call for a kata brief, so the brief alone carries the task. Give each agent a `task_name` of lowercase letters, digits, and underscores.

| Cursor | Codex |
| --- | --- |
| `subagent_type: generalPurpose` | Omit `agent_type`. |
| `poteto-agent`, `comment-sicko` | `agent_type: "kata-agent"`, `agent_type: "comment-sicko"`. |
| The `model:` line in `kata-agent`'s file | Resolve `model` and `reasoning_effort` through [Start a delegate](workflow.md#start-a-delegate). Omit only arguments that still inherit when spawning `kata-agent`. |
| `readonly: true` | `agent_type: "explorer"`. The brief also says "do not edit files", and you check `git status` afterward. |
| `readonly: false` | Omit `agent_type`, or keep the role the step names. |
| `environment: "cloud"` | Tell the worker to create its own `git worktree` on the branch or commit it checks out, and to work only there. |
| `environment: "local"` | Omit. |
| `cloud_base_branch: <b>` | Tell the worker to check out `<b>` first. |
| `run_in_background: true` | Omit. `spawn_agent` already runs the agent in the background. |
| `resume` | `followup_task` to the agent while it is still live. Otherwise spawn a new agent and paste the earlier result into its brief. |
| `file_attachments` | List the paths in the brief. |

## Models

Resolve a model family to the current model name with `~/.agent-shared/bin/codex-model <family>`, such as `~/.agent-shared/bin/codex-model astra`, at each spawn. Never write a versioned name from memory. When that script is absent, use the model name the profile gives for the harness, and say which.

| Cursor | Codex |
| --- | --- |
| `claude-<family>-<version>-<effort>[-fast]`, such as `claude-opus-5-5-xhigh` | `opus` and `fable` are `astra`, `sonnet` is `sol`, `haiku` is `luna`. Pass the resolved `model` and `reasoning_effort: "<effort>"`. Drop `-fast`. |
| `gpt-<version>-<family>[-<effort>]` | The resolved `model` for `<family>`, with `reasoning_effort: "<effort>"` when the slug names one. |
| A `grok-*`, `gemini-*`, or other unsupported slug | Report the model as unsupported on Codex. |
| `auto` or `inherit-parent` | Omit `model`. |
| The `pstack-models.mdc` rule, `~/.cursor/rules/pstack-models.mdc` | `~/.codex/kata-models.md`. Codex does not load it on its own, so read it before you pick a model for a role. If the file or the role's line is missing, use the role in `policies/models.json` (inherit when unset). |
| A role value `<family> <effort>`, such as `astra high` | The resolved `model` for `<family>` and `reasoning_effort: "<effort>"`. |

## setup-kata

Read and write the role override in `~/.codex/kata-models.md`. Follow the installed `setup-kata` skill. The file may contain a JSON profile block and older per-playbook role lines. The JSON entry takes precedence for the same role. Leave an unrelated older choice intact.

## Paths

| Cursor | Codex |
| --- | --- |
| `.cursor/skills/`, `~/.cursor/skills/` | `.agents/skills/`, `~/.agents/skills/` |
| `~/.cursor/plugins/`, `.cursor-plugin/plugin.json` | `~/.codex/plugins/cache/`, `.codex-plugin/plugin.json` |
| `.cursor/rules/*.mdc`, always-applied rules | `AGENTS.md`. Codex never reads `.mdc` files. The model rule is the exception. See Models. |
| `https://github.com/cursor/plugins/blob/main/pstack/<path>` | `<kata>/<path>` when that file exists. The plugin ships the skills, `docs/guide/`, and `README.md`. Read the local copy and never fetch it. Give the user the URL when they need a link. |
| Transcripts in `~/.cursor/projects/<slug>/agent-transcripts/` | `~/.codex/sessions/<yyyy>/<mm>/<dd>/rollout-*.jsonl`. Each rollout records its working directory, so read only rollouts for this workspace. The newest one is the current session, and each subagent writes its own rollout. |

## Cursor-only features

Codex has no Cursor Automations, Bugbot, Cursor cloud agents, or built-in PR tool. When a step needs one, put one line in your reply, `Skipped in Codex: <step>. <reason>.`, then go on to the next step. Do not stop, ask, or retry. When a later step needs what the skipped step made, such as a URL or a key, leave a placeholder and name it in the line.

| Cursor | Codex |
| --- | --- |
| Cursor Automations: routines, `update_state` routine calls, `api2.cursor.sh/automations` webhooks, routine wakes, and `SendToUser` secret requests | Skip with the line. |
| Bugbot | Bugbot comments on a GitHub PR are ordinary review threads, so triage them with the forge command that the step gives. Skip a step that starts, waits for, or configures Bugbot when the PR has no Bugbot check or comment. |
| Cursor cloud agents | `environment: "cloud"` maps to a worktree, as in Subagent fields. Skip a step that needs the cloud agent itself, such as its dashboard status or its own machine. |
| A built-in PR tool | Use the forge command that the step gives, such as `gh pr create`. That is not a skip, so write no line. |

## Kata: review goes to review-gate

Code review in kata is the dotfiles `review-gate` skill, not an adversarial multi-model panel. `review-gate` splits Spec (does the change match the frozen request and acceptance criteria) from Correctness (is it right, including design premises), and the coordinator decides each finding on its evidence.

- Locate it through the skill catalog first. Fallbacks: `~/.codex/skills/review-gate/SKILL.md` in a dotfiles deployment. kata does not copy `review-gate` into the plugin.
- Pass the frozen spec and acceptance criteria (see Spec below), the full diff plus untracked file bodies, and the verification evidence. A blocking finding is fixed and rechecked by the lane that raised it.
- If `review-gate` is unavailable, the review is not passed. Report that. Never fall back to an adversarial panel, and never report an unreviewed change as success.
- Design and plan questions are settled by the normal design discussion (architect, prototypes, spec confirmation), not by routing them into `review-gate` or any adversarial review.

## Kata: Arena compares designs only

Arena stays, for design comparison only: architecture, API and interface shape, module boundaries, or competing technical options where independent proposals pay for themselves. The default is two candidates, one per harness when both are available (see `policies/models.json`). The parent reads every proposal, picks on stated criteria, and may graft the best parts into one design.

Never use Arena to race the same implementation task, compete finished implementations, compete reviews, or hunt defects adversarially, and do not start it mechanically on small changes. Candidates produce a design artifact (types, signatures, boundaries, rationale, plus a limited prototype only when a design question needs one), never a full implementation. Grafting between candidates means the parent folds design decisions in by hand.

## Kata delegation

Use [the shared workflow](workflow.md#start-a-delegate) for roles, model and effort, context modes, and brief contents. Use the native `spawn_agent` tool with `agent_type: "kata-agent"` and `fork_turns: "none"`. Give each writable slice its own worktree or working directory. Use `wait_agent` to collect results. Keep this role when omitting inherited model or effort arguments.

If Codex reports that the role is unavailable and no child started, use a fresh `default` child only when it can run with the same permissions and restrictions. Keep the model, effort, context mode and brief. Include the body of the installed plugin's `agents/kata-agent.md` in the brief. Report the substitution. Never use this fallback for a permission denial or a required independent reviewer.

For a delegate assigned to Claude, open the installed `agent-delegation` skill and use its `references/to-claude.md` procedure. Use the review-gate procedure for review; its coordinator chooses and runs the review lanes.

Use [the shared principle settings](workflow.md#resolve-a-principle) and [code review procedure](workflow.md#review-a-finished-change) from any direct kata skill invocation.

## Monitoring

For a known event, use the CLI's existing watcher, such as `gh run watch`, and wait for its result. For other predicates, recheck on an interval in the current session. Use the host's scheduler only for a future run requested by the user. Keep the exit predicate and report the event or final check that satisfies it.

## Authoring a skill

Use the installed skill-authoring skill when available. Otherwise follow the existing project layout for Agent Skills. Write a folder with a `SKILL.md`, a YAML `name` matching the folder and a `description` that states when to use it. Use references for supporting material, resolve links, and test the described task in the target CLI. Follow the project's existing validation, permission and review rules.

## Measurement

Follow [Record the run](workflow.md#record-the-run) for task, delegate, review, and completion events. The CLI hooks collect available session data. Use the kata usage tool to inspect results without making a model request.
