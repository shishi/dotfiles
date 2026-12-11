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
| The `model:` line in `kata-agent`'s file | It holds no slug. Pass `model` and `reasoning_effort` on every `spawn_agent` call that uses `kata-agent`, resolved from the Kata model profiles below, so no Cursor slug reaches the API. |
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
| A `grok-*`, `gemini-*`, or other non-OpenAI slug | Omit `model` so the agent runs on the session model, and say so. |
| `auto` or `inherit-parent` | Omit `model`. |
| The `pstack-models.mdc` rule, `~/.cursor/rules/pstack-models.mdc` | `~/.codex/kata-models.md`. Codex does not load it on its own, so read it before you pick a model for a role. If the file or the role's line is missing, use the role in `policies/models.json` (inherit when unset). |
| A role value `<family> <effort>`, such as `astra high` | The resolved `model` for `<family>` and `reasoning_effort: "<effort>"`. |

## setup-kata

Follow `setup-kata` with these changes:

- Detect. The detected models are the families in the model list of the `spawn_agent` description, each with an effort from its reasoning efforts. Write a model as `<family> <effort>`, such as `astra xhigh`. The effort is the last token, so the budget step works as written.
- Defaults. Setup writes `inherit-parent` for every role unless a detected model is confirmed for it; map a detected slug with the rows above when one is chosen.
- Write. Write `~/.codex/kata-models.md` with no frontmatter, then the comment lines, the `# budget` line, and one line per role from step 5. Overwrite the whole file. Never put the role lines in `AGENTS.md`.
- Drop the retired adversarial-reviewers line when an older rule file carries it.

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

## Kata: subagent context modes

`policies/models.json` sets `context.default` to `scoped`. Every kata subagent brief states its mode.

- `scoped` (default): the brief carries the goal, scope, spec, acceptance criteria, the playbook step, the linked principles, project instructions, test requirements, constraints, and decisions already made. The subagent works from the brief and reads only the linked leaves. When it needs more, it reads the additional skill, playbook, principle, or project document itself and names what it added.
- `full`: the subagent reads the `kata-mode` skill in full before working, as upstream `kata-agent` does. Use it to compare against scoped, or when the brief cannot carry what the task needs.

Either way the parent owns the playbook and progress. A subagent does not start a new root kata run, and re-delegates only when its brief authorizes it, with the purpose and depth stated. The same rule binds a subagent reached through the other harness.

## Kata: spec before implementation

Scale the written spec to the task: a small change needs the request and acceptance criteria; ordinary features need a spec and a short plan; complex work adds design and plan; important architecture goes through architect, with Arena only when independent designs are worth it. Freeze the request and acceptance criteria before implementation, because `review-gate` checks Spec against that frozen text. Do not rewrite them afterwards to fit the implementation. When the request legitimately changes, record the change explicitly and check against the new text.

## Kata: principle applicability

`policies/principles.json` in the plugin root lists each principle's state (`enabled`, `adapted`, `disabled`, `inherit`) with per-stack overrides. Precedence, highest first: the target project's `.kata/principles.json`, the target stack's entry for the area being changed, the plugin's `policies/principles.json`, then the upstream default (apply the principle). A repository with several stacks picks per area, not per repository. With no setting anywhere, apply the principle as upstream writes it. Language-specific behavior belongs in the config, never as new fixed dependencies inside a principle's body.

## Kata: model profiles

`policies/models.json` gives each role (`architecture`, `implementation`, `research`, `verification`) a harness, a model, and a reasoning level, each `inherit` by default. `inherit` means the parent session's setting: omit `model` and `reasoning_effort` on the spawn. A concrete value names a harness-family model for that harness only; map it with the Models table above, and resolve the current model name with `~/.agent-shared/bin/codex-model <family>` when that script is present.

- Precedence is: the role's line in `~/.codex/kata-models.md` (the user's setup choice), then the role in `policies/models.json`, then inherit the parent model. Skill defaults in kata name roles and profiles, never fixed model generations.
- If a configured model is unavailable in the target harness, say so and omit `model` for that spawn. Never silently substitute a different model, and never raise a role to a costlier model on your own.
- Arena candidates come from `models.arena.candidates`. The parent records which harness, model, and reasoning each candidate and each delegated run actually used.

## Kata: calling Claude from a Codex kata run

Use the other harness only when it helps: an independent Arena design candidate, a `review-gate` lane, a bounded investigation, or a slice of parallel work. The dotfiles skills `cross-cli-review` (review lanes) and `agent-delegation` (delegated work) define the exact forms; the shapes are:

- Review lane: one `claude -p --model <model> --effort <effort> --permission-mode dontAsk --tools Read,Grep,Glob` run over a prepared input file, with no shell or edit tools. Record the run with `~/.agent-shared/bin/agent-run-record.sh` when present.
- Delegated work: one non-interactive Claude run over a prompt file in its own work directory, returning the structured result the brief asks for. The coordinator checks the returned files and diff itself.
- Every cross-harness brief names the task, the run's parent id, and the allowed depth. The delegatee does not start a kata run, does not run `review-gate` again, and does not delegate onward. That is the recursion guard, in both directions.

## Kata: measurement

`<kata>/tools/kata-record.py` appends one JSON line per run or review result to the events file (`policies/models.json` → `measurement.eventsFile`, default `~/.local/state/kata/events.jsonl`). `<kata>/tools/kata-usage.py` aggregates those events plus `~/.local/state/agent-runs` records by task, harness, model, context mode, skill, playbook, and kata version, and compares `scoped` against `full`. Token figures keep their provenance (`measured`, `estimated`, `unavailable`); cumulative and incremental usage are never summed together, and a parent and child are counted under their own run ids. Measurement never calls an LLM, and a measurement failure never blocks the work.
