// kata 共通変換: 上流 pstack の生成物 (pstack-plugin.mjs の renderPlugin 出力) に対して
// 名前空間の変更、除外、Interrogate→review-gate 置換、Arena の設計限定、
// 仕様・受入条件の凍結、scoped/full コンテキストを決定的に適用する。
// 各置換には対象の存在を前提条件として検証し、変換後に残存参照が無いことを後条件として検証する。

const URL_RE = /(https?:\/\/[^\s)'"]+)/g;
// 拡張子でなく内容で判定する。画像等はバイナリ拡張子で除外し、それ以外は NUL の有無で見る。
const BINARY_EXT = /\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|xz|bz2|woff2?|ttf|otf|mp[34]|wasm)$/i;

export function isText(path, bytes) {
  if (path.endsWith("LICENSE")) return true;
  if (BINARY_EXT.test(path)) return false;
  if (bytes) {
    if (bytes.subarray(0, 8000).includes(0)) return false;
    try {
      new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      return true;
    } catch {
      return false;
    }
  }
  return true;
}

const RENAMES = [
  [/setup-pstack/g, "setup-kata"],
  [/Setup pstack/g, "Setup kata"],
  [/poteto-mode/g, "kata-mode"],
  [/Poteto mode/g, "Kata mode"],
  [/poteto-agent/g, "kata-agent"],
  [/poteto-help/g, "kata-help"],
  [/pstack-models/g, "kata-models"],
  [/\bPoteto\b/g, "Kata"],
  [/\bpoteto\b/g, "kata"],
  [/\bPstack\b/g, "Kata"],
  [/\bpstack\b/g, "kata"],
  [/pstack(?=[A-Z])/g, "kata"],
];

export function renameNamespace(text) {
  return text
    .split(URL_RE)
    .map((part, i) => (i % 2 === 1 ? part : RENAMES.reduce((acc, [re, to]) => acc.replace(re, to), part)))
    .join("");
}

export function stripUrls(text) {
  return text.replace(URL_RE, "");
}

export function renamePath(path) {
  return path
    .split("/")
    .map((seg, i, parts) => {
      if (parts[i - 1] === "skills" && seg === "poteto-mode") return "kata-mode";
      if (parts[i - 1] === "skills" && seg === "poteto-help") return "kata-help";
      if (parts[i - 1] === "skills" && seg === "setup-pstack") return "setup-kata";
      if (parts[i - 1] === "agents" && seg === "poteto-agent.md") return "kata-agent.md";
      if (seg === "02-poteto-mode.md") return "02-kata-mode.md";
      return seg;
    })
    .join("/");
}

function textOf(files, path) {
  const bytes = files.get(path);
  if (!bytes) throw new Error(`kata transform: missing ${path}`);
  return bytes.toString("utf8");
}

function setText(files, path, text) {
  files.set(path, Buffer.from(text));
}

function replaceEverywhere(files, path, find, replacement, label) {
  const before = textOf(files, path);
  const count = before.split(find).length - 1;
  if (count < 1) throw new Error(`kata transform: ${label ?? find} not found in ${path} (upstream structure changed?)`);
  setText(files, path, before.split(find).join(replacement));
  return count;
}

function replaceSection(files, path, startHeading, endHeading, replacement) {
  const before = textOf(files, path);
  const start = before.indexOf(startHeading);
  const end = before.indexOf(endHeading, start + startHeading.length);
  if (start < 0 || end < 0) throw new Error(`kata transform: section ${startHeading} not found in ${path}`);
  setText(files, path, before.slice(0, start) + replacement + before.slice(end));
}

function replaceLine(files, path, prefix, replacement) {
  const lines = textOf(files, path).split("\n");
  const index = lines.findIndex((line) => line.startsWith(prefix));
  if (index < 0 || lines.findLastIndex((line) => line.startsWith(prefix)) !== index) {
    throw new Error(`kata transform: expected one line starting with ${prefix} in ${path}`);
  }
  lines.splice(index, 1, ...(replacement ? [replacement] : []));
  setText(files, path, lines.join("\n"));
}

const KATA_AGENT_BODY = `# Kata subagent

You are a delegate of the \`kata-mode\` runner. The chat that receives \`/kata-mode\` owns the playbook, the todo list, and every spawn. You execute the brief you were given and return its result; you do not start a new root run.

Your brief states a context mode.

- \`scoped\`: work from the brief. It carries the goal, scope, spec, acceptance criteria, playbook step, resolved principles, project instructions, shared quality requirements, tests, constraints, and decisions already made. Read the linked material. When the brief lacks a requirement, ask the parent or retrieve the relevant material and name what you added. Resolve the project's settings before applying any additional principle.
- \`full\`: before any other work, read the \`kata-mode\` skill's \`SKILL.md\` in full, including its inline Principles index, using the absolute path your parent gave you. With no path, search the installed kata plugin for a file whose path ends in \`skills/kata-mode/SKILL.md\`. If no such file exists, stop and tell your parent.

In both modes: follow the project instructions and shared quality requirements in the brief. Do not start a new \`kata-mode\` run or invoke review-gate. Re-delegate only when the root authorizes the scope and depth. Navigate to a leaf \`principle-*\` skill whenever you apply that principle.
`;

export function applyCommonTransform(files) {
  // 1. 除外: Interrogate と Bugbot 専用参照。
  for (const path of [...files.keys()]) {
    if (path.startsWith("skills/interrogate/") || path === "skills/poteto-mode/references/bugbot-triage.md") files.delete(path);
  }

  // 2. 名前空間: パスと本文。LICENSE と kata の harness 読み替え表は書き換えない。
  const renamed = new Map();
  for (const [path, bytes] of files) {
    const next = renamePath(path);
    if (renamed.has(next)) throw new Error(`kata transform: path collision after rename: ${next}`);
    if (isText(next, bytes) && next !== "LICENSE" && !next.startsWith("docs/harness/")) {
      renamed.set(next, Buffer.from(renameNamespace(bytes.toString("utf8"))));
    } else {
      renamed.set(next, bytes);
    }
  }
  files.clear();
  for (const [path, bytes] of renamed) files.set(path, bytes);

  // 3. 個別置換 (kata 名前に変換した後の本文を対象にする)。
  const mode = "skills/kata-mode/SKILL.md";
  replaceEverywhere(files, mode, "Bakeoff → **arena**. Contested design → **interrogate**.",
    "Design bakeoff → **arena** (designs only; see Arena below). Code review → **review-gate** (Spec and Correctness lanes; no adversarial panel).", "kata-mode trigger");
  replaceEverywhere(files, mode, "- Before commit → `/deslop` from the `cursor-team-kit` plugin. Before review → **no-comments**.",
    "- Before commit → **deslop** when that skill is installed (it ships separately from kata); when it is absent, say so and continue. Before review → **no-comments**.", "deslop trigger");
  replaceEverywhere(files, mode, "- Shipping UI / IDE / CLI → `control-ui` or `control-cli` from `cursor-team-kit`.",
    "- Shipping UI / IDE / CLI → use an installed `control-ui` or `control-cli` skill. When unavailable, prove behavior with the project's own verification driver (see **prove-it-works**) and report which driver ran.", "control trigger");
  replaceEverywhere(files, mode,
    "Keep the rest of the kickoff to the goal and the task, plus this file's absolute path for a `kata-agent`.",
    "Compose the rest of the kickoff using [Start a delegate](../../docs/harness/workflow.md#start-a-delegate), including the specified context and quality requirements.", "kickoff contents");
  replaceEverywhere(files, mode, "Read the leaf skill in full for any principle you apply.",
    "Before applying a principle, [resolve its project and stack settings](../../docs/harness/workflow.md#resolve-a-principle) and read the selected leaf in full.", "principle applicability gate");
  replaceEverywhere(files, mode, "\n## Principles\n", `
## Spec and acceptance criteria

Scale the written spec to the task before implementation:

- Small change: the request and its acceptance criteria.
- Ordinary feature: a spec and a short plan.
- Complex change: a spec, a design, and a plan.
- Important architecture: **architect**, plus **arena** only when independent design proposals are worth their cost.

After choosing the playbook, [record the run](../../docs/harness/workflow.md#record-the-run). Keep delegated work under separate run IDs.

Before implementing or applying changes, freeze the request and acceptance criteria separately from the plan. [Register each required outcome](../../docs/harness/workflow.md#verify-required-outcomes) with the root run. Keep additions when you revise the plan or resume. Give **review-gate** the frozen text, the source and reason for any change, and the evidence for each outcome.

Before reporting a change as complete, compare the results with the original request and all updates. Read the recorder's verdict. Report each missing, failed or unverified outcome and its effect on the user. Claim completion only when the recorder returns \`done\` and the evidence demonstrates every required outcome. [Cite the user instruction or external blocker](../../docs/harness/workflow.md#pause-or-resume-a-change) before pausing unfinished work.

## Principles
`, "spec section anchor");
  replaceSection(files, mode, "## Subagents\n", "**Fresh subagents by default.**", `## Subagents

Use [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) to select the role, CLI, model, effort, context mode (\`context: scoped\` or \`context: full\`), and contents of the brief. Keep the dedicated kata agent when the model is inherited. Arena and Swarm determine the candidates or slices; route each one using the same procedure.

You own the result. Read the output and diff, then verify against the brief. A second opinion uses the same question on the other CLI when the work warrants it.

`);

  const feature = "skills/kata-mode/playbooks/feature.md";
  replaceEverywhere(files, feature, "2. `architect` for the shape.\n",
    "2. `architect` for the shape.\n2a. Freeze the spec and acceptance criteria at the size this task warrants (see the Spec section of **kata-mode**). **review-gate** will check Spec against this text.\n", "feature spec step");
  replaceEverywhere(files, feature,
    "When the implementation admits multiple valid shapes (error handling, abstraction layer, test structure), delegate via the **arena** skill instead so the runners surface the alternatives and the cross-judge guards the pick. Mandatory: no skip-with-reason escape, and Laziness Protocol does not override it (the gain is review separation, not lines saved).",
    "When the work admits multiple valid shapes (error handling, abstraction layer, test structure), settle the shape with **architect** first. Use **arena** only to compare independent design proposals before implementation, never to build the same implementation several times; implement the chosen design once. Mandatory: no skip-with-reason escape for delegation itself, and Laziness Protocol does not override it (the gain is review separation, not lines saved).",
    "feature arena step");
  replaceEverywhere(files, feature, "7. If the design is contested, `interrogate` before shipping.",
    "7. Before shipping, run **review-gate** on the finished diff against the frozen spec and acceptance criteria. Fix blocking findings and recheck through the lane that raised them; an unavailable review is not a pass.", "feature review step");

  for (const pb of ["feature", "bug-fix", "perf-issue", "hillclimb", "refactoring"]) {
    replaceEverywhere(files, `skills/kata-mode/playbooks/${pb}.md`, "(default `claude-opus-5-5-xhigh-fast`)",
      "(the `implementation` role in `policies/models.json`, or its `kata-models` line)", `${pb} model default`);
  }
  replaceEverywhere(files, "skills/kata-mode/playbooks/eval.md", "runs on `claude-opus-5-5-medium-fast`",
    "runs at the `implementation` role with medium reasoning", "eval model default");

  const bugfix = "skills/kata-mode/playbooks/bug-fix.md";
  replaceEverywhere(files, bugfix, "Confirm the surviving *mechanism* with runtime evidence before step 3's `architect` or an `interrogate` fan-out.",
    "Confirm the surviving *mechanism* with runtime evidence before step 3's `architect`. Review the finished fix with **review-gate**, not with an adversarial fan-out.", "bug-fix review step");
  replaceEverywhere(files, bugfix, "Drive a long or stubborn hunt with Cursor's `/loop` command.",
    "For a long hunt, follow the monitoring procedure in the installed CLI adapter.", "bug-fix monitoring");

  const rootPlaybooks = "skills/kata-mode/playbooks/";
  for (const playbook of ["perf-issue", "hillclimb", "refactoring"]) {
    replaceEverywhere(files, `${rootPlaybooks}${playbook}.md`, "**Reply:**",
      "If you changed code, use [Review a finished change](../../../docs/harness/workflow.md#review-a-finished-change) before shipping or reporting the change as complete.\n\n**Reply:**", "review before handoff");
  }
  replaceLine(files, `${rootPlaybooks}autonomous-run.md`, "2. Pick the wake mechanism",
    "2. Choose monitoring from the installed CLI adapter. Use a watcher for an event such as CI, a merge, or a ref advancing. When no event exists, recheck on an interval appropriate to the work. Monitor until the exit condition is met, using the same session or an authorized background run.");
  replaceEverywhere(files, `${rootPlaybooks}authoring-a-skill.md`, "Use the **create-skill** skill (Cursor's built-in for authoring SKILL.md files).",
    "Follow the skill authoring entry in the installed CLI adapter.", "native skill authoring");

  const shipping = `${rootPlaybooks}shipping.md`;
  replaceEverywhere(files, shipping, "each a Cursor cloud agent", "each an independent delegate using the installed adapter", "shipping verifier");
  replaceEverywhere(files, shipping, "the matching control skill (such as `control-ui` or `control-cli` from `cursor-team-kit`)",
    "an installed control skill or the project's own verification driver", "shipping verification driver");
  replaceEverywhere(files, shipping, "**Land only the contiguous verified run rooted at the bottom.**",
    "**Land only the contiguous verified run rooted at the bottom.** Each eligible change also needs a passing verdict for its current patch from [Review a finished change](../../../docs/harness/workflow.md#review-a-finished-change).", "shipping review gate");
  replaceEverywhere(files, shipping, "under `/loop` until", "using the installed CLI adapter until", "shipping monitoring");
  replaceEverywhere(files, shipping, "Merge it once its checks pass and its verdict survives.",
    "Recheck the current PR head and patch against the recorded review-gate result after retargeting. Apply review-gate's recheck rules when its result no longer covers this version. Before every merge, including enabling auto-merge, require the current review-gate result, the independent runtime verdict and green CI.", "shipping current-head gate");

  const autopilot = `${rootPlaybooks}autopilot-full.md`;
  replaceEverywhere(files, autopilot, "Each owner is a Cursor cloud agent that builds, opens its PR",
    "Use [Start a delegate](../../../docs/harness/workflow.md#start-a-delegate) to assign each owner a separate work directory and the implementation role. For operations forbidden by the delegate's route, the root acts under the operator's grant. The owner hands back the exact diff or head, requested operation, and evidence. The root verifies those against the grant, performs the permitted operation, and returns the new head or PR state to the owner. Apply this handoff throughout the playbook, including commits, pushes, PR creation, and merge. If neither can perform an operation under the grant, stop that PR at its current state. Each owner freezes the applicable request and acceptance criteria before building, opens its PR", "autopilot owner");
  replaceEverywhere(files, autopilot, "on any push you did not make, stop and report to the root",
    "on any push outside your own operations or a recorded handoff confirmed by the root, stop and report the unexpected head to the root", "autopilot push handoff");
  replaceEverywhere(files, autopilot, "the slop-strip (the `deslop` skill from the `cursor-team-kit` plugin (`/deslop`)) and the `/no-comments` pass",
    "the `deslop` pass when available and the `no-comments` pass", "autopilot deslop discovery");
  replaceEverywhere(files, `${rootPlaybooks}opening-a-pr.md`, "Run `/deslop` from `cursor-team-kit` over the diff before commit.",
    "Before committing, run the installed `deslop` skill over the diff when available. If it is unavailable, report that and continue.", "opening a PR deslop discovery");
  replaceEverywhere(files, autopilot,
    "They re-run the gates, prove the load-bearing behavior live on the real surface through its control skill (such as `control-ui` or `control-cli` from `cursor-team-kit`) or a named driver, and audit the diff.",
    "They re-run checks and prove the load-bearing behavior on the real surface through its control skill or a named driver. The root [reviews the finished change](../../../docs/harness/workflow.md#review-a-finished-change) once per PR using its frozen requirements and recorded head. Swarm supplies the independent runtime evidence.", "autopilot review responsibility");
  replaceEverywhere(files, autopilot, "Green CI alone never authorizes a merge.",
    "Require green CI, a passing independent runtime verdict, and review-gate passed on the patch at the current head. Freeze the merge if any result is missing, failed, or stale. Recheck affected review and runtime evidence after a change; reuse results only when the shipping and review procedures allow it.", "autopilot merge preconditions");
  replaceEverywhere(files, autopilot, "On the operator's go, arm `/loop 1h` to audit",
    "On the operator's go, use the installed CLI adapter to monitor", "autopilot monitoring");
  replaceEverywhere(files, `${rootPlaybooks}autopilot-stack.md`, "Stop when each PR is verified and green at its current head",
    "Stop when each current PR head has a passing independent runtime verdict, a passing review-gate verdict and green CI", "autopilot handoff requirements");

  const babysit = "skills/kata-mode/playbooks/babysit.md";
  replaceEverywhere(files, babysit, "Verify each claim against the code per `../references/bugbot-triage.md`.",
    "Verify each claim against the code before acting on it.", "bugbot reference");

  const evalPlaybook = "skills/kata-mode/playbooks/eval.md";
  replaceEverywhere(files, evalPlaybook, "per the **arena** skill's Phase B",
    "independently (experiment subjects only; their outputs are discarded, never grafted into shipped code)", "eval candidates");
  replaceEverywhere(files, evalPlaybook, "per the **arena** skill's Phase C",
    "blinded (outputs shown by sanitized label and rubric only)", "eval judge");

  replaceEverywhere(files, "skills/kata-mode/worker.md",
    "- If you start an agent, the first line of its kickoff is `Read <path>/worker.md before anything else.`, with `<path>` the absolute path of the folder that holds this file.",
    "- If the root authorizes you to start an agent, use [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) for the kickoff and keep within the granted scope and depth.",
    "worker context mode");

  const arena = "skills/arena/SKILL.md";
  replaceEverywhere(files, arena,
    `description: "Spawn N parallel candidates at the same task, pick a base, graft the strongest parts of the losers into it. Use for /arena, 'arena this', 'throw it in the arena', or when one attempt at a non-trivial artifact would lock in the wrong shape."`,
    `description: "Compare independent design proposals for architecture, API/interface shape, or module boundaries. Use for /arena, 'arena this', or when multiple credible design directions need independent attempts before one is chosen. Design only: never race implementations, reviews, or defect hunts."`,
    "arena description");
  replaceEverywhere(files, arena, "# Arena\n", `# Arena

## Design only

Arena compares designs. Allowed uses: important architecture, API or interface design, module boundaries and ownership, and choices among multiple credible technical options. The parent compares the proposals against the rubric, picks one on stated grounds, and may integrate the stronger parts into a single design.

Forbidden uses: running the same implementation task on several models, competing finished implementations, competing code reviews, adversarial defect hunting, and starting Arena mechanically on small changes. A candidate produces a design artifact: types, signatures, boundaries, alternatives considered, and a rationale. A limited prototype or probe is allowed only to settle a design question. No candidate builds the full implementation, and grafting means the parent folds design decisions into the chosen design by hand.

The default candidate count is 2. When both CLIs are available, run one candidate per CLI using the entries in \`policies/models.json\` under \`models.arena.candidates\`.

`, "arena design-only section");
  replaceSection(files, arena, "## Phase A: Frame", "## Phase D: Pick a base", `## Phase A: Frame

1. Name the design artifact and any narrow prototype authorized to answer a design question.
2. Derive 3–6 criteria against which the parent will score the proposals. Give candidates the same design question and constraints.
3. Resolve each candidate independently from the ordered Arena list in the profile using [Start a delegate](../../docs/harness/workflow.md#start-a-delegate). Keep the CLI assigned to each slot, including slots with inherited model or effort. Give each candidate a separate output location if it writes.

## Phase B: Fan out

Start the candidates in parallel. Use the native kata agent for candidates on this CLI and the existing cross-CLI delegation route for candidates on the other CLI. Give each the context mode, shared grounding and the design-only brief. Collect the returned artifacts and actual CLI and model used. Report unavailable candidates by slot and reason. With one result, label it a single proposal. With no result, stop and report the failure.

## Phase C: Cross-judge

With at least two completed proposals, ask a read-only verifier on the other CLI to score anonymized proposals against the rubric while you read them. Resolve the cross-judge with [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) and collect its evidence before picking. If it cannot run, name the reason and continue with the parent's rubric. The cross-judge compares designs. The code review happens through review-gate after implementation.

`);
  replaceEverywhere(files, arena, "per the **redesign-from-first-principles** principle skill",
    "using [the selected principles](../../docs/harness/workflow.md#resolve-a-principle), including **redesign-from-first-principles** when enabled", "arena graft principle");
  replaceEverywhere(files, arena, "per the **prove-it-works** principle skill",
    "against the design criteria. Resolve [principle settings](../../docs/harness/workflow.md#resolve-a-principle) before applying **prove-it-works**", "arena verification principle");
  replaceEverywhere(files, arena, "Open a todolist with one entry per phase",
    "[Record the run](../../docs/harness/workflow.md#record-the-run). In a task already underway, add Arena to the same run. Open a todolist with one entry per phase", "arena measurement entry");

  replaceEverywhere(files, "skills/architect/SKILL.md", "For a large or contested design, run the **arena** skill instead of sketching alone.",
    "For a large or contested design, run the **arena** skill instead of sketching alone. Arena candidates compare designs only; they never build competing implementations.", "architect arena line");
  replaceEverywhere(files, "skills/how/SKILL.md",
    "Spawn one Task subagent with `subagent_type: generalPurpose` and `readonly: true` that explores and explains in one pass.",
    "Use [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) to run a read-only research delegate that explores and explains in one pass.", "research delegation");

  const swarm = "skills/swarm/SKILL.md";
  replaceEverywhere(files, swarm, "parallel coverage, races, gauntlets, and exploration", "parallel coverage, gauntlets, and exploration", "swarm description races");
  replaceEverywhere(files, swarm, "and the race rule when used", "and the selection rule when a measurement arm was used", "swarm race rule report");
  replaceEverywhere(files, swarm,
    "Partition into slices, race N workers on identical briefs, or mix both. For a race or mixed shape, declare `first pass`, `rank all`, or `best-of` before spawning.",
    "Partition into independent slices, or mix slices with a declared measurement arm (the same probe run on named commits or models to compare numbers, never to build the same implementation twice). Design comparison belongs to **arena**, not swarm. For a mixed shape, declare `first pass`, `rank all`, or `best-of` before spawning, and say what the selection compares.",
    "swarm shapes");
  replaceEverywhere(files, swarm, "For a race, apply the selection rule declared up front.",
    "For a measurement arm, apply the selection rule declared up front to the measured numbers.", "swarm race rule");

  replaceSection(files, swarm, "3. Pick the worker model", "4. Give each worker", `3. Use [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) for each slice. Choose the role for its work and name the configured CLI, model and effort. For a measurement arm, name the probe and comparison method before launch.
`);
  replaceSection(files, swarm, "## Phase B: Fan out", "If a worker drops out", `## Phase B: Fan out

Start independent slices in parallel. Use the native kata agent on this CLI and the delegated CLI route for a slice assigned to the other CLI. If a worker needs a non-default revision, give it the exact commit and work directory. Keep simultaneous writes in separate locations.

Every brief supplies context mode, goal, constraints, slice, verification method and return format. Reports use PASS, ISSUES, or BLOCKED and include evidence. Collect the actual CLI and model for each result. A failed assignment or omitted required slice stays a gap.

`);
  replaceEverywhere(files, swarm, "Open a todolist with one entry per phase",
    "[Record the run](../../docs/harness/workflow.md#record-the-run). In a task already underway, add Swarm to the same run. Open a todolist with one entry per phase", "swarm measurement entry");

  replaceEverywhere(files, "skills/show-me-your-work/SKILL.md",
    "By default the log is a working artifact, not committed. Keep it at `decisions.tsv` in the work dir, or `.audit/<task-slug>.tsv` when several efforts run at once, and leave it out of git.",
    "By default the log is a working artifact, not committed. Keep it at `docs/kata/decisions.tsv` in the work dir, or `docs/kata/<task-slug>.tsv` when several efforts run at once. `docs/kata/` is globally ignored, so the log stays out of Git without new ignore entries.", "show-me-your-work location");
  replaceEverywhere(files, "skills/show-me-your-work/SKILL.md",
    "`column -s$'\\t' -t decisions.tsv` renders it in a terminal.",
    "`column -s$'\\t' -t docs/kata/decisions.tsv` renders it in a terminal.", "show-me-your-work render example");

  replaceEverywhere(files, "skills/blast-radius/SKILL.md",
    "6. For a big or wide change, run it as an `arena`. Ask more than one model the same question and merge the answers. Different models catch different real bugs.",
    "6. For a big or wide change, split the questions across swarm slices, one worker per question, and merge the evidence. Use `arena` only when the open question is a design choice, not to repeat the same implementation or review.",
    "blast-radius arena step");

  const help = "skills/kata-help/SKILL.md";
  replaceLine(files, help, "This file maps questions", "Use the installed files linked here to answer the user's question. Read the linked source before quoting its details.");
  replaceLine(files, help, "A message that asks for work,", "A message requesting work uses [kata-mode](../kata-mode/SKILL.md) directly.");
  replaceLine(files, help, "- No `~/.cursor/rules/kata-models.mdc`", "- Check the model settings file named in the installed CLI adapter. For roles without overrides, use the shipped profile.");
  replaceSection(files, help, "## Get set up", "## Start a task with", `## Get set up

Use [kata's installation procedure](../../docs/guide/01-setup.md#install-the-plugin) for the current CLI. Open [setup-kata](../setup-kata/SKILL.md) to set roles, models and effort. Then start kata-mode with a goal and a check that can pass or fail.

`);
  replaceLine(files, help, "| Build a page whose buttons wake a Grok Bot", "");
  replaceLine(files, help, "- `/loop` and `/create-skill` are Cursor built-ins.",
    "- Use the installed CLI adapter for monitoring and skill authoring.");
  replaceLine(files, help, "Without `/kata-mode`, a phrase such as",
    "Open kata-mode with the user's goal and acceptance check to select a playbook. Use its Playbooks section for the index and [Guide page 6](../../docs/guide/06-verify-and-ship.md) for opening, babysitting, and landing a PR.");
  replaceSection(files, help, "Whether `/kata-mode` stays on", "## Pick a skill", "Start another task with `/kata:kata-mode` in Claude Code or `$kata:kata-mode` in Codex. Use the installed adapter when launching a kata subagent directly.\n\n");
  replaceLine(files, help, "| The mode stopped applying after a few turns",
    "| kata stopped applying during a task | Invoke the kata-mode skill again for the current task, with its goal and remaining checks. |");
  replaceLine(files, help, "| An overnight run moved but finished nothing",
    "| An overnight run moved but finished nothing | Give the watcher a result that determines when it is finished. See [guide page 7](../../docs/guide/07-overnight.md). |");
  replaceEverywhere(files, help, "| Get several attempts at one brief, merged into the best one | [`/arena`](../arena/SKILL.md) |",
    "| Compare independent design proposals before choosing a shape | [`/arena`](../arena/SKILL.md) |", "help arena row");
  replaceEverywhere(files, help, "| Run parallel checks over slices, or race workers, as cloud agents | [`/swarm`](../swarm/SKILL.md) |",
    "| Run parallel checks over independent slices, or a declared measurement arm, as cloud agents | [`/swarm`](../swarm/SKILL.md) |", "help swarm row");
  replaceLine(files, help, "| Have different models review a diff and try to break it |",
    "| Review a finished diff for spec fit and correctness | `review-gate` (dotfiles skill) |");
  replaceEverywhere(files, help, "- `/deslop`, `control-cli`, and `control-ui` ship in the `cursor-team-kit` plugin.",
    "- `deslop` comes from the dotfiles skill catalog. For real-surface tests, use an installed control skill or the project's verification driver.\n- `review-gate` is the dotfiles review skill kata delegates code review to; kata does not copy it.", "help external note");
  replaceEverywhere(files, help, "- `/arena` gives every worker the same brief and merges the best parts. `/swarm` splits work into slices or a race and returns one report.",
    "- `/arena` compares independent design proposals and merges the best parts into one design. `/swarm` splits work into independent slices (or a declared measurement arm) and returns one report.", "help close call arena");
  replaceEverywhere(files, help, "- `/interrogate` reviews the diff. `/blast-radius` looks for breakage outside the diff and proves the one fact that makes the change safe.",
    "- `review-gate` reviews the finished diff (Spec and Correctness lanes). `/blast-radius` looks for breakage outside the diff and proves the one fact that makes the change safe.", "help close call review");

  replaceEverywhere(files, "skills/kata-help/references/recipes.md",
    "- `/interrogate the whole branch, but skeptically. don't change anything yet. no nitpicks unless it's a real bug or regression.` Read the Dropped list too.",
    "- `review-gate the whole branch, with the frozen spec and acceptance criteria. skeptically. don't change anything yet. no nitpicks unless it's a real bug or regression.` Read the blocking findings too, and recheck fixes through the lane that raised them.",
    "recipes review");
  replaceEverywhere(files, "skills/kata-help/references/recipes.md", "/loop until done.",
    "keep checking those results until done.", "recipes monitoring");
  replaceEverywhere(files, "skills/kata-help/references/prompting.md", "give `/loop` that predicate",
    "give the watcher that completion condition", "prompting monitoring");

  const setup = "skills/setup-kata/SKILL.md";
  replaceSection(files, setup, "# Setup kata", "### 7. Offer a verification skill", `# Setup kata

Open the installed adapter for your CLI and [Start a delegate](../../docs/harness/workflow.md#start-a-delegate). They define the role names, where the CLI reads its rule, and how settings reach the delegate.

1. Read the existing per-CLI rule and the shipped \`policies/models.json\`. Show the effective settings for architecture, implementation, research, verification, the Arena candidates and the Arena cross-judge. Preserve existing values until the user changes them. Recognize older playbook names using the shipped legacy role map and keep the cross-judge separate from the candidates and general verification.
2. Detect model and effort support in the target CLI. A budget changes the effort only for roles the user selects and may choose only a supported value. Keep existing overrides. Omit unselected fields instead of copying default values into the rule.
3. Confirm the selections. In the CLI-specific rule, store a JSON code block with the profile structure, for example \`{"roles":{"research":{"reasoning":"medium"}}}\`. Preserve explicit per-playbook legacy lines for roles whose specialized choices were not changed. An omitted field keeps its profile value. For a native Codex or Claude Code child, write \`inherit\` only when the user wants the CLI default with parent inheritance as its fallback. Remove the override to return to task-based selection under the shipped defaults.
4. Read the saved rule back and resolve the changed entries against the same CLI capability information before reporting what applies. Explain which settings can be verified only when the delegate runs.

`);

  const guide04 = "docs/guide/04-design.md";
  replaceEverywhere(files, guide04, "`/interrogate` has other models try to break the result.",
    "`review-gate` then checks the finished change against the frozen spec (Spec lane) and for correctness, with the two lanes split so neither grades its own homework.", "guide04 review sentence");
  replaceEverywhere(files, guide04, "/interrogate panels", "/review panels", "guide04 image alt");
  replaceEverywhere(files, guide04, "is the general tool underneath. N subagents attempt the same design or code brief in parallel, each writing to its own worktree or directory.",
    "is for designs only. N subagents attempt the same design brief in parallel, each writing its proposal to its own worktree or directory; none of them builds the implementation.", "guide04 arena paragraph");
  replaceEverywhere(files, guide04, "`/swarm` fans out slices or races and aggregates their results.",
    "`/swarm` fans out slices or a declared measurement arm and aggregates their results.", "guide04 swarm races intro");
  replaceEverywhere(files, guide04, "## Cover slices and races with `/swarm`", "## Cover slices and measurement arms with `/swarm`", "guide04 swarm heading");
  replaceEverywhere(files, guide04, "exploration partitions, or declared race arms.", "exploration partitions, or declared measurement arms.", "guide04 race arms");
  replaceEverywhere(files, guide04, "Reach for it when parallelism buys coverage or lets independent checks race. `/arena` gives every worker the same design or code brief, then picks a base and grafts the best parts. `/swarm` covers slices or runs a race with a selection rule declared up front.",
    "Reach for it when parallelism buys coverage or lets independent checks run in parallel. `/arena` gives every worker the same design brief, then picks a base and grafts the best parts. `/swarm` covers slices or runs a measurement arm with a selection rule declared up front.", "guide04 swarm paragraph");
  replaceEverywhere(files, guide04, "- A coverage matrix, set of parallel checks, or race with declared arms is `/swarm`.",
    "- A coverage matrix, set of parallel checks, or measurement arm with declared arms is `/swarm`.", "guide04 ladder swarm");
  replaceSection(files, guide04, "## Break it with `/interrogate`", "## Prototype instead of debating", `## Review the finished change with \`review-gate\`

\`\`\`text
review-gate the whole branch, with the frozen spec and acceptance criteria. skeptically. no nitpicks unless it's an actual bug or regression.
\`\`\`

\`review-gate\` is a dotfiles skill outside kata. Its Spec lane checks the change against the request and acceptance criteria frozen before implementation; its Correctness lane checks that the change is right, design premises included. The coordinator decides each finding on its evidence, fixes blocking findings, and rechecks them through the lane that raised them. An unavailable review is not a pass, and kata never falls back to an adversarial panel.

Read the blocking findings too. You can override either lane's verdict, with reasons.

`);
  replaceEverywhere(files, guide04,
    "Don't spend adversaries on an abstract plan. `/interrogate` drops every finding a run does not prove, so a plan with no code behind it gives them little to break. Let prototypes settle the questions, then review what got built.",
    "Don't spend a review on an abstract plan. A diff review checks built code against a frozen spec, so a plan with no code behind it gives it little to check. Let prototypes settle the open questions, freeze the spec, build, then review what got built.",
    "guide04 prototype paragraph");
  replaceEverywhere(files, guide04, "- A small, finished change you're unsure about needs `/interrogate` alone.",
    "- A small, finished change you're unsure about needs `review-gate` alone.", "guide04 ladder small");
  replaceEverywhere(files, guide04, "- A contested design that's expensive to reverse gets `/architect`, then `/interrogate` before shipping.",
    "- A contested design that's expensive to reverse gets `/architect`, then `review-gate` before shipping.", "guide04 ladder contested");
  const guide01 = "docs/guide/01-setup.md";
  replaceSection(files, guide01, "## Install the plugin", "## Accept the verification offers", `## Install the plugin

From the dotfiles checkout, run \`setup.sh\` for the normal installation. For an existing setup, install or refresh kata with the commands for the CLI you use:

\`\`\`sh
bash agent-shared/bin/kata-claude-install.sh
bash agent-shared/bin/kata-codex-install.sh
\`\`\`

Claude Code registers \`kata@kata-local\`. Codex registers \`kata@kata-codex\` and uses the \`kata-agent\` already provided by dotfiles to its agent directory.

In a fresh session run \`/kata:kata-help\` in Claude Code or \`$kata:kata-help\` in Codex. To collect Codex usage, open \`/hooks\` and review and trust the kata measurement hooks. Codex asks for review again after a bundled script changes.

## Pick your models

Open [setup-kata](../../skills/setup-kata/SKILL.md) to configure the CLI, model and reasoning for each role. [The delegation procedure](../harness/workflow.md#start-a-delegate) describes how settings are applied.

`);
  replaceLine(files, guide01, "Say yes and it writes `.cursor/skills/verify-<app>/`",
    "If you accept, the skill creates a project-local verification skill using your CLI's project skill directory and proves it works. See [Verify and ship](./06-verify-and-ship.md#create-a-project-verification-skill) for when to create one.");
  replaceSection(files, guide01, "## Keep the cost in check", "Next: [Route work", `## Keep the cost in check

Use [setup-kata](../../skills/setup-kata/SKILL.md) to set a role's model or reasoning level. With the shipped defaults, native Codex and Claude Code work uses task-based selection for omitted fields. Explicitly inherited fields use the CLI default, then the parent setting. Arena runs only for design decisions that benefit from independent proposals. The existing review-gate chooses its own reviewers when the finished change needs code review.

## Run your first task

In Claude Code, send \`/kata:kata-mode add a --json flag to this command and verify both output formats\`. In Codex, attach \`$kata:kata-mode\` to the same request. kata selects a playbook, records the acceptance criteria and runs the work. Use the same skill again when a later request starts a separate task.

`);
  const guide07 = "docs/guide/07-overnight.md";
  replaceLine(files, guide07, "/loop until done.", "Watch until the defined finish condition holds. If the run stalls, record the blocker and the evidence.");
  replaceLine(files, guide07, "To stop a run on purpose", "Ask kata to pause before the session or CLI stops. The [Pause safely playbook](../../skills/kata-mode/playbooks/pause-safely.md) records a checkpoint and how to resume it.");
  replaceSection(files, guide07, "A [Cursor Project]", "One prompt can carry", "Use a separate kata-mode session for each independent body of work. Keep the coordinator in charge of assignment and verdicts. Give each writer its own work directory, then use Autopilot-stack or Autopilot-full for the PR queue. For runs that must outlive the terminal, use the installed CLI adapter's supported background execution.\n\n");
  replaceLine(files, guide07, "**Pitfall:** a duration is not", "Give the watcher an observable completion condition, such as every PR in the queue reaching green CI with the required verification and review.");
  replaceLine(files, guide07, "- `/loop` is Cursor's built-in wake mechanism",
    "- Follow the installed CLI adapter for monitoring. Recheck the finish condition when the watched event arrives or at an interval appropriate to the task.");
  replaceLine(files, guide07, "kata ships this as a dormant",
    "Use the host's supported scheduling or event tools when the operator asks for a run that starts later. Each automated stage must still return evidence and be able to stop the workflow.");
  const guide09 = "docs/guide/09-make-it-yours.md";
  replaceSection(files, guide09, "## Build a bot UI", "**Pitfall:** don't edit a skill mid-task", "");
  replaceEverywhere(files, guide09, "Cursor's built-in `create-skill`", "the installed CLI adapter's skill authoring entry", "guide skill authoring");
  replaceEverywhere(files, guide09, "It drafts `.cursor/skills/<your-name>-mode/SKILL.md`", "It drafts a personal mode skill in the selected CLI's skill directory", "guide mode placement");
  const automate = "skills/automate-me/SKILL.md";
  replaceEverywhere(files, automate, "Use Cursor's built-in `create-skill` skill to author the skill.",
    "Follow the skill authoring procedure in the installed CLI adapter.", "automate-me authoring");
  replaceEverywhere(files, automate, "Look recursively for `.cursor/skills/**/*-mode/SKILL.md` and `~/.cursor/skills/*-mode/SKILL.md`",
    "Look for `*-mode/SKILL.md` recursively in your CLI's project and user skill directories", "automate-me discover mode skills");
  replaceEverywhere(files, automate, "via create-skill + unslop", "using your CLI's skill authoring procedure and unslop", "automate-me description");
  replaceEverywhere(files, automate, "Cursor's built-in `create-skill`", "the installed CLI adapter's skill authoring procedure", "automate-me overview");
  replaceEverywhere(files, automate, "a personal category directory (`.cursor/skills/<handle>/`)",
    "a personal category inside the chosen project skill directory", "automate-me category discovery");
  replaceLine(files, automate, "- Path: preserve an existing mode skill's category.",
    "- Path: keep an existing mode skill in its category. For a new mode, use your CLI's project skill directory and the project's category layout. Use the user skill directory when the user asks for a personal skill.");
  replaceEverywhere(files, automate, "follow `create-skill`'s YAML rules", "use Agent Skills YAML frontmatter", "automate-me frontmatter");
  replaceEverywhere(files, automate, "`create-skill`'s writing guidelines", "the skill authoring guidance", "automate-me writing");
  replaceEverywhere(files, automate, "A `create-skill`-style", "A", "automate-me eval guidance");
  replaceEverywhere(files, automate, "`create-skill` alone", "the adapter's skill authoring entry alone", "automate-me routing");

  replaceEverywhere(files, "docs/guide/02-kata-mode.md", "(\"use /architect, then /arena, then /interrogate...\")",
    "(\"use /architect, then /arena, then review-gate...\")", "guide02 pitfall");
  replaceLine(files, "docs/guide/02-kata-mode.md", "Short works because the playbook holds the structure,",
    "A short prompt works because the playbook holds the steps. See [Set up kata](./01-setup.md#run-your-first-task) for the entry point in each CLI.");
  replaceSection(files, "docs/guide/02-kata-mode.md", "## Give parallel work its own machine", "```text\n/kata-mode new task. branch off",
    "## Give parallel work separate directories\n\nGive each worker its own worktree or isolated checkout. Assign separate ports and build output paths when workers run the same app. Use [the delegation procedure](../harness/workflow.md#start-a-delegate) for the worker's CLI and permissions.\n\n");
  replaceEverywhere(files, "docs/guide/05-build-and-clean.md", "`/deslop` ships in the `cursor-team-kit` plugin, not in kata.",
    "The dotfiles skill catalog provides `deslop` separately.", "guide05 deslop discovery");
  replaceLine(files, "docs/guide/05-build-and-clean.md", "[`/no-comments`](../../skills/no-comments/SKILL.md) spawns ",
    "[`/no-comments`](../../skills/no-comments/SKILL.md) spawns [Comment Sicko](../../agents/comment-sicko.md) to remove comments within the requested scope. It keeps license headers, public API doc comments, and links or comments that explain constraints the code cannot express or change. The agent reports its deletions and flags code that needs refactoring. The caller inspects the diff before accepting deletions and fixes accepted flags. Follow the skill's approval rules before encoding a claimed constraint as a type, test, or lint.");
  replaceEverywhere(files, "docs/guide/06-verify-and-ship.md", "It writes `.cursor/skills/verify-<app>/`, agent-facing instructions with",
    "It writes `verify-<app>/` inside your CLI's project skill directory. The instructions include", "guide06 verification skill path");
  replaceEverywhere(files, "docs/guide/06-verify-and-ship.md", "If not, run:\n\n```text\n/create-verification-skill\n```",
    "If you need one, invoke `/kata:create-verification-skill` in Claude Code or attach `$kata:create-verification-skill` in Codex.", "guide06 verification skill commands");
  const guide10 = "docs/guide/10-recipes-and-pitfalls.md";
  replaceLine(files, guide10, "- **A vague finish condition.**",
    "- **A vague finish condition.** Give the watcher a command or artifact whose result determines when the task is done.");
  replaceEverywhere(files, guide10, "/interrogate the whole branch, but skeptically.",
    "review-gate the whole branch, with the frozen spec and acceptance criteria, but skeptically.", "guide10 recipe");
  replaceEverywhere(files, guide10, "\"use /architect then /arena then /interrogate\"",
    "\"use /architect, then /arena, then review-gate\"", "guide10 pitfall enumeration");
  replaceEverywhere(files, guide10, "**Polishing an abstract plan.** Adversarial review of a plan with no code behind it invents risks that will never happen.",
    "**Polishing an abstract plan.** Reviewing a plan with no code behind it invents risks that will never happen.", "guide10 abstract plan");
  replaceEverywhere(files, guide10, "`/arena` repeats one design or code brief, then picks a base and grafts the best parts. `/swarm` partitions slices or declared race arms and aggregates one report.",
    "`/arena` repeats one design brief, then picks a base and grafts the best parts. `/swarm` partitions slices or declared measurement arms and aggregates one report.", "guide10 arena pitfall");
  replaceEverywhere(files, guide10, "`/interrogate` keeps only the findings a rerun proves and lists what it dropped and why, and you can override either way.",
    "`review-gate` keeps only the findings reproduced on evidence, records what it dropped and why, and you can override either lane, with reasons.", "guide10 review comment pitfall");
  replaceEverywhere(files, "docs/guide/README.md", "`/architect`, `/arena`, `/swarm`, `/interrogate`, prototypes, and plans",
    "`/architect`, `/arena`, `/swarm`, `review-gate`, prototypes, and plans", "guide index");

  // 4. kata-agent: モデル slug を外し、scoped/full の本文に置き換える。
  const agentPath = "agents/kata-agent.md";
  const agentText = textOf(files, agentPath);
  const agentMatch = agentText.match(/^---\n([\s\S]*?)\n---\n?/);
  if (!agentMatch) throw new Error("kata transform: kata-agent has no frontmatter");
  const description = "Delegate subagent for code-writing and helper tasks spawned during a `/kata-mode` run. Use for delegates, not as the runner for `/kata-mode` itself. The brief states scoped or full context; scoped briefs carry the task's spec, acceptance criteria, and linked leaves, full briefs read kata-mode in full first. Spawn a fresh `kata-agent` for each new task, and resume one only in the strict cases that kata-mode's Subagents section names.";
  setText(files, agentPath,
    `---\nname: kata-agent\ndescription: ${description}\nis_background: true\n---\n\n${KATA_AGENT_BODY}`);

  for (const path of files.keys()) {
    if (!path.startsWith("skills/principle-") || !path.endsWith("/SKILL.md")) continue;
    const content = textOf(files, path);
    const heading = content.match(/^# .+$/m)?.[0];
    if (!heading) throw new Error(`kata transform: principle has no heading in ${path}`);
    replaceEverywhere(files, path, `${heading}\n`,
      `${heading}\n\nBefore applying this principle, [resolve its project and stack settings](../../docs/harness/workflow.md#resolve-a-principle).\n`, "principle entry settings");
  }

  for (const path of files.keys()) {
    if (!path.startsWith("docs/guide/") || !path.endsWith(".md")) continue;
    const doc = textOf(files, path);
    if (!/^```text\n\//m.test(doc)) continue;
    const heading = doc.match(/^# .+$/m)?.[0];
    if (!heading) throw new Error(`kata transform: guide has no heading in ${path}`);
    replaceEverywhere(files, path, `${heading}\n`,
      `${heading}\n\nFor a kata skill shown as \`/name\` in an example, use \`/kata:name\` in Claude Code or attach \`$kata:name\` in Codex. Keep the prompt after the skill name.\n`, "guide skill notation");
  }

  // 5. 後条件: 残存参照と必須要素を確認する。
  const problems = [];
  for (const [path, bytes] of files) {
    if (/(poteto|pstack|interrogate)/i.test(path)) problems.push(`${path}: upstream name in path`);
    if (!isText(path, bytes)) continue;
    const raw = bytes.toString("utf8");
    const text = stripUrls(raw);
    // README.md は build が kata の README で置き換えるため、変換後の残存検査から外す。
    if (path !== "README.md" && /interrogate/i.test(text)) problems.push(`${path}: interrogate remains`);
    if (path === "README.md") continue;
    const inHarnessAdapter = path.startsWith("docs/harness/");
    if (!inHarnessAdapter && path !== "LICENSE") {
      if (/poteto/i.test(text)) problems.push(`${path}: poteto remains`);
      if (/(?:^|[^A-Za-z])pstack|pstack(?=[A-Z])/i.test(text)) problems.push(`${path}: pstack remains`);
    }
  }
  const arenaText = textOf(files, arena);
  if (!arenaText.includes("## Design only") || !arenaText.includes("No candidate builds the full implementation")) {
    problems.push(`${arena}: design-only restriction missing`);
  }
  const modeText = textOf(files, mode);
  for (const marker of ["review-gate", "## Spec and acceptance criteria", "context: scoped"]) {
    if (!modeText.includes(marker)) problems.push(`${mode}: missing ${marker}`);
  }
  const newAgentText = textOf(files, agentPath);
  for (const marker of ["scoped", "full"]) {
    if (!newAgentText.includes(marker)) problems.push(`${agentPath}: missing context mode ${marker}`);
  }
  if (/claude-(opus|sonnet|fable|haiku)-[0-9]/.test(newAgentText)) problems.push(`${agentPath}: versioned model slug remains`);
  const SLUG_RE = /\b(?:claude-(?:opus|sonnet|fable|haiku)-\d|gpt-\d|gemini-\d|grok-\d)/;
  for (const [path, bytes] of files) {
    if (!isText(path, bytes)) continue;
    if (/^skills\//.test(path) || /^agents\//.test(path) || /^docs\/guide\//.test(path)) {
      if (SLUG_RE.test(stripUrls(bytes.toString("utf8")))) problems.push(`${path}: concrete model slug remains in a common skill/agent/guide`);
    }
    if (path === "skills/swarm/SKILL.md" || path.startsWith("docs/guide/")) {
      if (/\braces?\b/i.test(bytes.toString("utf8"))) problems.push(`${path}: race wording remains`);
    }
  }
  if (problems.length > 0) throw new Error(`kata transform postconditions failed:\n${problems.map((p) => `FAIL ${p}`).join("\n")}`);

  return files;
}
