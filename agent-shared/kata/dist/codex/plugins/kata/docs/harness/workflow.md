# Kata workflow

Use your CLI's adapter in this directory for native tool calls. Resolve paths under the installed kata plugin. Use the dotfiles delegation skills from the current skill catalog for cross-CLI calls.

## Start a delegate

1. Select the work's role: `architecture` for design, `research` for evidence gathering, `implementation` for changes, or `verification` for independent testing. Arena uses the ordered `models.arena.candidates` list. The cross-judge runs on the other CLI. Resolve its settings in this order: `arena.judge.<cli>` in the rule file, the matching legacy `arena cross-judge pool` entry, `models.arena.judge.<cli>` in the profile, then generic verification settings that apply to the judge CLI. Resolve remaining inherited values as in step 2. Preserve separate candidate, cross-judge, and general verification settings.
2. Start with the entry in `policies/models.json` and merge the parent CLI's explicit JSON overrides from its `kata-models.md`. For older rule files, prefer a line named for the current playbook to a general role line. An older setting supplies model and effort for the selected CLI, if that CLI supports them. Match older Arena entries to their own CLI and keep any unmapped choices visible for the user to resolve. Resolve `harness: inherit` to the parent CLI. Resolve model and effort separately. For each `inherit`, apply the selected CLI's `harnessDefaults` first. Keep concrete values. Resolve only the fields that still inherit:
   - For another CLI, use its `agent-delegation` assignment and model defaults. Pass the result to its launcher.
   - For native Arena candidates and judges, omit the argument. Also omit it if the user's rule explicitly sets that field to `inherit`.
   - For other native Codex and Claude Code work, read `agent-delegation` and its native child table. Select the model or effort for the actual task and pass it at launch. Other native CLIs omit the argument.
3. Resolve model families through the selected CLI's adapter. Validate explicit model and effort choices against the available tool or CLI before use. If the CLI rejects either value or is unavailable, report the failed assignment. Retry only with a choice the user has already authorized. Review-gate selects its own models.
4. Select `scoped` or `full` from the task override or `context.default` in `policies/models.json`. Start the brief with the absolute path to `skills/kata-mode/worker.md`, name the context mode, and give the path to `skills/kata-mode/SKILL.md`. A scoped brief supplies goal, scope, specification, acceptance criteria, relevant playbook step, selected principle leaves, project instructions, tests, constraints, and decisions. Include the shared quality bar from `worker.md` and the relevant project rules: the required checks and user-path evidence, failure handling, and who owns review. Set the expected result and require the child to report checks it ran, failures and checks it could not run. The coordinator owns code review. A full brief makes the child read kata-mode in full first and carries the same acceptance and quality requirements. In either mode, it may retrieve necessary missing material.
5. Use the native `kata-agent` for a kata brief even when model and effort are inherited. For the other CLI, follow `agent-delegation` and its target-specific CLI reference. Include the installed `kata-agent` instructions in the delegated brief, start in that slice's work directory, and set `AGENT_DELEGATED_SESSION=1` through the adapter. Use the read-only route for research or design prose returned as text. When work must write, use the approved writable scope and give each delegate a separate location. A delegate never opens a root kata run, invokes review-gate, or delegates onward unless the root separately grants the exact delegation scope and depth. Return the outcome to the root.

## Resolve a principle

Choose the relevant stack for the files or operation at hand. Resolve the principle from `.kata/principles.json` in the project, then the matching stack in the installed `policies/principles.json`, then that file's common settings, then the upstream principle. In each file use the matching stack before the common `overrides` and `default`.

An entry may be a state string or an object such as `{"state":"adapted","guidance":"Use the generator's existing validation entry point."}`. Use `enabled` to apply the shipped leaf, `disabled` to skip that principle, and `inherit` to continue to the next setting. `adapted` uses the entry's guidance to apply the leaf at that scope. If guidance is missing, report the invalid setting and continue to the next one. In mixed repositories, resolve the settings for each affected stack. Before sending a scoped brief, give the delegate the resolved leaves and guidance. Recheck the settings when a delegate needs a new leaf. Skipping a principle leaves a required verification step in force.

## Review a finished change

Before changing code, freeze the request, acceptance criteria and base revision. Record changes to the specification with their source and reason. Before shipping a finished diff, invoke the existing `review-gate` skill with the frozen criteria, full diff and untracked additions, exact head and verification evidence. Use the finding dispositions and rechecks from that skill. Keep the review result with the head and patch it covers. A missing, failed, or stale result stops shipping. If the current head matches the prior head and reviewed patch, use that verdict. When the patch changes, follow review-gate's recheck rules. Keep independent user-path verification and CI as separate requirements.

## Record the run

If `measurement.enabled` in `policies/models.json` is active, use `python3 <kata>/tools/kata-record.py` with each event as JSON on stdin. Use an opaque task ID and a separate run ID for each attempt. Keep session IDs when the CLI exposes them. The recorder reads the CLI's session environment when possible. Report recording failures separately and continue the work.

One coordinator owns the root run from start through completion. A skill called within that run adds its skill and step names to the existing `run_id`, then returns without closing it. A direct Arena or Swarm invocation starts and closes a root only when it is the entry point for a new task. Work executed by a separate session is a delegate run.

- At start, record `task_id`, `run_id`, `harness`, `context_mode`, `playbook`, `started_at` and `status: "running"`. Include the actual model and effort when available. For changes, [register the required outcomes](#verify-required-outcomes).
- For each delegate, record its own `run_id`, the same `task_id`, and `parent_run_id`. Use the observed child `session_id` when available. For a noninteractive delegate, use `agent_run_id` with the basename returned by the existing dotfiles run recorder. Use the result to report the actual CLI and outcome.
- Before review, add all known review targets to the root record's `review_target_ids` list. Use stable opaque IDs, one per change. Record each completed attempt with the nested JSON object shown below. Use a one-based attempt number within each target and `pass`, `fail`, or `unavailable` for each verdict. Record only the finalized verdict for the patch it covers. Link each actual review delegate to the same root. For a native delegate, record its session ID. For a separate CLI, link the returned `RUN_RECORD` with `agent_run_id` or record the session before it ends. Record unavailable usage when a lane ran and its consumption cannot be retrieved.
- Before the final reply, update the same run with `finished_at`, `status`, `acceptance`, `retries`, `reworks`, and the test outcome. For changes, include the [final checks](#verify-required-outcomes). Use `unavailable` when no acceptance result exists. A blocked or interrupted run has its own status.

```json
{"task_id":"task-example","run_id":"root-example","review_gate":{"target_id":"change-example","attempt":1,"spec":"pass","correctness":"pass"}}
```

Replace the example IDs, attempt, and verdicts with the actual values. Check the attempt count and rates in the task summary from `kata-usage.py`. Check an individual verdict in the JSONL event with the matching task, run, target, and attempt.

Claude Code and Codex hooks can read native session metadata. For other CLIs, use the observed data available to the coordinator. Never start a model call just to measure usage. Keep usage and review evidence in their own events. Do not enter guessed usage, copy prompts or source into an event, or count a CLI's aggregate usage and its children as separate consumption.

## Verify required outcomes

The coordinator runs these checks for implementation and deployment. Use `python3 <kata>/tools/kata-record.py` with JSON on stdin. Include the harness at the start. Let the recorder read the root session ID from `CODEX_THREAD_ID`, `CLAUDE_CODE_SESSION_ID`, `OPENCODE_SESSION_ID` or `ANTIGRAVITY_CONVERSATION_ID`. If the variable is absent, supply the native session ID. With measurement off, the recorder keeps only the checklist in `~/.local/state/kata/checks.jsonl`. Keep evidence outside version control.

1. Before work, derive required outcomes from the request and applicable instructions. Assign a separate ID to each independently verifiable target. Keep the source, expected behavior and target for each ID. Separate implementation from activation and continued operation. Add `"required_checks":["c1","c2"]` to the start event. Check the returned session and IDs against the request.
2. Register additions with the same run ID. Earlier IDs remain required. Preserve the task ID on retries. If the user withdraws an outcome, record the change and reason. Report the old scope as incomplete and register the revised scope as a new task.
3. After registration, test the requested version with the usual tools. Use assertions that produce output and fail when the required behavior is absent. Record the actual target files in `targets`. Mark inconclusive or indirect results `unavailable`. For a run with registered review targets, record both verdicts for each target before closing. Include at least one independent check from another session. For independent acceptance, include the linked delegate's `source_run_id` and cite its session.
4. Before reporting, reread the request and updates. Check that the registered IDs cover them all. Include every result, the acceptance verdict and the test status in the closing event.

Give the independent reviewer the original request, applicable instructions, root run ID, outcome mapping, exact version, commands and results. Have the reviewer derive the required outcomes independently. For each unmet requirement, including omissions from the mapping, the reviewer submits `{"run_id":"root-example","independent_checks":["c2"]}` directly to the recorder using the actual root ID and check IDs. Reuse existing IDs where possible. If the reviewer cannot write the record, the coordinator registers the same IDs and returns the recorded list to the reviewer for confirmation. Keep the reviewer's other work in its own run.

Read back the returned run ID and independent checks. A late finding follows the task to its current attempt. Register only newly reported gaps. Reporting an existing ID again reopens it and invalidates earlier evidence.

For each independent check, link a verifier from another session to the current run. After registration, the verifier checks the affected target and version and submits a separate event from that session. Use the same evidence fields as the final check, including the verifier's linked run ID. For example:

```json
{"run_id":"root-example","verified_checks":{"c2":{"status":"pass","source_run_id":"child-example","evidence":"path/to/rollout.jsonl","line":42,"targets":["path/to/target"]}}}
```

The recorder reads the verifier's session ID from its CLI environment. The coordinator includes the identical evidence under `checks` at completion. If the verifier cannot submit the result, use another linked session with access to the record and repeat the verification. Keep the outcome pending until it succeeds.

Use a separate assertion for each required outcome. A single execution reused for several checks leaves them outstanding. Cite each command's JSONL transcript path and one-based line number. Use the completed command event in Codex, the synchronous Bash result in Claude Code, or a completed step with an exit code in Antigravity. In OpenCode, supply `message_id` and `call_id` for the shell result in the local session database. The recorder reads the actual output and exit code, or the tool result when Claude Code omits the code. It checks file timestamps and records digests of the current files and command result. It cannot establish whether the command tested the intended behavior or whether the reviewer was independent.

For example, these events register two outcomes and report one missing result.

```json
{"task_id":"task-example","run_id":"root-example","harness":"codex","session_id":"session-example","playbook":"feature","status":"running","required_checks":["c1","c2"]}
```

```json
{"run_id":"root-example","status":"partial","acceptance":"unavailable","tests":{"status":"pass"},"checks":{"c1":{"status":"pass","evidence":"path/to/rollout.jsonl","line":42,"targets":["src/main.py"]},"c2":{"status":"unavailable"}}}
```

Use the returned `status`, `outstanding` and `issues` in the report. An omitted result counts as missing even after a previous pass. Continue authorized work on outstanding outcomes. If the recorder fails or returns no verdict, report the gap and the results you verified directly.

### Pause or resume a change

`python3 <kata>/tools/kata-record.py --pending SESSION_ID` lists unfinished root changes. Codex, Claude Code, OpenCode and Antigravity check this list before going idle. A partial result, error or unsupported claim of a blocker leaves the change pending.

Respect user cancellation. Record `cancelled` for an interruption and `blocked` when all authorized paths require the user. Include outstanding checks. Cite a native interruption, approval request or authentication challenge when the CLI supplies one. For example, a Codex interrupt can supply `"pause":{"reason":"user_stop","evidence":"path/to/rollout.jsonl","line":42}`. Use `approval_required` for a Codex approval event and `authentication_required` for a Claude Code authentication error.

Check the returned verdict. Ordinary messages and failed commands leave the work pending. Explain what remains and what allows work to resume. If the CLI cannot attest to a pause, the monitor asks once to recheck it. The task stays incomplete. New user input or a changed decision enables another reminder. Once the user resumes or the blocker clears, record `running` on the same run and finish the outstanding work.
