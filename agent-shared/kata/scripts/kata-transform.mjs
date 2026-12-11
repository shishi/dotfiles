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

const KATA_AGENT_BODY = `# Kata subagent

You are a delegate of the \`kata-mode\` runner. The chat that receives \`/kata-mode\` owns the playbook, the todo list, and every spawn. You execute the brief you were given and return its result; you do not start a new root run.

Your brief states a context mode.

- \`scoped\` (default): work from the brief alone. It carries the goal, scope, spec, acceptance criteria, the playbook step, the linked principles, project instructions, test requirements, constraints, and decisions already made. Read only the linked principle and playbook leaves. When the brief lacks something the task needs, read the additional skill, playbook, principle, or project document yourself, and name what you added in your result.
- \`full\`: before any other work, read the \`kata-mode\` skill's \`SKILL.md\` in full, including its inline Principles index, using the absolute path your parent gave you. With no path, search the installed kata plugin for a file whose path ends in \`skills/kata-mode/SKILL.md\`. If no such file exists, stop and tell your parent.

In both modes: follow the project instructions in the brief even when they are not repeated here. Do not start a new \`kata-mode\` run. Re-delegate only when the brief authorizes it, and state the purpose and depth. Navigate to a leaf \`principle-*\` skill whenever you apply that principle.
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
    "- Shipping UI / IDE / CLI → `control-ui` or `control-cli` from `cursor-team-kit` when those skills are installed; when they are absent, prove behavior with the project's own run method (see **prove-it-works**) and say so.", "control trigger");
  replaceEverywhere(files, mode, "Routed workflow skills (`interrogate`, `swarm`) set their own `subagent_type`.",
    "Routed workflow skills (`arena`, `swarm`) set their own `subagent_type`.", "routed skills");
  replaceEverywhere(files, mode, "the role models in the routed skills (`arena`, `swarm`, `interrogate`)",
    "the role models in the routed skills (`arena`, `swarm`)", "routed model roles");
  replaceEverywhere(files, mode, "Diverse review and design panels: one runner each on `claude-fable-5-2-high`, `claude-opus-5-5-high-fast`, and `gemini-4-neon-xhigh`.",
    "Design panels (Arena): the candidates in `policies/models.json`, by default one Claude seat and one Codex seat, model and reasoning inherited unless the profile names one.", "panel defaults");
  replaceEverywhere(files, mode, "because `kata-agent` defaults to Opus 5.5", "because `kata-agent` carries no model of its own", "agent model clause");
  replaceEverywhere(files, mode, "- Code, prose, and judgment: `claude-opus-5-5-xhigh-fast`.\n- Trivial mechanical edits: `claude-opus-5-5-high-fast`.",
    "- Code, prose, and judgment: the `implementation` role in `policies/models.json`, or its line in the `kata-models` rule when one exists. With neither, inherit the parent model.\n- Trivial mechanical edits: the `implementation` role one reasoning step below its profile value.", "model role defaults");
  replaceEverywhere(files, mode, "**Fable 5.2 is an exception.** It runs outside a panel only when the user named it for this task or two Opus 5.5 xhigh runs of the same brief failed its check. Say which. Difficulty alone never qualifies.",
    "**A costlier model is an exception.** A model outside the profile runs only when the user named it for this task or two runs of the same brief at the profile's model failed its check. Say which. Difficulty alone never qualifies.", "panel exception");
  replaceEverywhere(files, mode, "**Match the model to the job.** Start from the role's line or default, keep its family, and set the level the job needs. The `/setup-kata` budget sets each role's starting level. Panel seats keep their listed level. Raise any other role one step, up to xhigh, for the hardest or subtlest work, lower it one step for judgment, and two or more steps for routine work. No role runs above xhigh. Opus 5.5 always runs its `-fast` slug. Verification always runs on the `swarm workers` model, `claude-opus-5-5-high-fast` by default. A Gemini seat runs at `gemini-4-neon-xhigh` unless its line names another level. If the Task tool rejects a slug, never pass it again. Fall back to the role's line or default, then the calling skill's fallback, then the closest valid slug of the same family, then omit `model`. Say so.",
    "**Match the model to the job.** Precedence is: the role's line in the `kata-models` rule when one exists, then the role in `policies/models.json`, then inherit the parent model. An `inherit` value means omit `model` and `effort` / `reasoning_effort`. Keep the role's family, panel seats keep their listed level, and adjust reasoning one step up for the hardest work and down for routine work, never above the harness maximum. Verification uses the `verification` role. If the tool rejects a model, never pass it again: fall back to the role's line, then the profile value, then omit `model`. Say so.", "match model paragraph");
  replaceEverywhere(files, mode, "Read the leaf skill in full for any principle you apply.",
    "Read the leaf skill in full for any principle you apply. Before applying one, check its state in `policies/principles.json`, with the project's `.kata/principles.json` taking precedence: `disabled` means do not apply or cite it here; `adapted` means apply it in the form the project config describes for this stack; `inherit` and `enabled` mean apply it as written.", "principle applicability gate");
  replaceEverywhere(files, mode, "\n## Principles\n", `
## Spec and acceptance criteria

Scale the written spec to the task before implementation:

- Small change: the request and its acceptance criteria.
- Ordinary feature: a spec and a short plan.
- Complex change: a spec, a design, and a plan.
- Important architecture: **architect**, plus **arena** only when independent design proposals are worth their cost.

Freeze the request and acceptance criteria before implementation. **review-gate** checks its Spec lane against that frozen text, so do not rewrite the criteria afterwards to fit what was built. When the request legitimately changes, record the change and its reason, then check against the new text.

## Principles
`, "spec section anchor");
  replaceEverywhere(files, mode, "**Fresh subagents by default.**", `**Context modes.** Every brief states \`context: scoped\` (default) or \`context: full\`. Scoped briefs carry the goal, scope, spec, acceptance criteria, the playbook step, the linked principles, project instructions, test requirements, constraints, and decisions already made; the subagent reads only those leaves and fetches more only when the brief lacks what the task needs. Full briefs make the subagent read this skill in full first, as upstream does. Either way the subagent does not start a new root run, and re-delegates only when its brief authorizes the purpose and depth. Record the mode with the run for measurement.

**Fresh subagents by default.**`, "context modes paragraph");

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
    "- If you start an agent, the first line of its kickoff is `Read <path>/worker.md before anything else.`, with `<path>` the absolute path of the folder that holds this file.\n- State the context mode in every kickoff (`context: scoped` by default, or `context: full`). A scoped kickoff carries the goal, scope, spec, acceptance criteria, linked principles, project instructions, test requirements, and constraints, so the worker does not need to load the full kata-mode skill.",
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

The default candidate count is 2. When both harnesses are available, run one candidate per harness (see \`policies/models.json\`, \`models.arena.candidates\`); the parent model and reasoning inherit unless the profile or \`kata-models\` says otherwise.

`, "arena design-only section");
  replaceEverywhere(files, arena, "by default `claude-fable-5-2-high`, `claude-opus-5-5-high-fast`, and `gemini-4-neon-xhigh`",
    "by default the two candidates in `policies/models.json` (one Claude seat and one Codex seat, model and reasoning inherited unless the profile names one)", "arena runners default");
  replaceEverywhere(files, arena, "by default `claude-opus-5-5-high-fast`, `gemini-4-neon-xhigh`",
    "from `policies/models.json` (`models.arena.candidates`), first entry from another harness or vendor", "arena judge default");

  replaceEverywhere(files, "skills/architect/SKILL.md", "For a large or contested design, run the **arena** skill instead of sketching alone.",
    "For a large or contested design, run the **arena** skill instead of sketching alone. Arena candidates compare designs only; they never build competing implementations.", "architect arena line");

  const swarm = "skills/swarm/SKILL.md";
  replaceEverywhere(files, swarm, "parallel coverage, races, gauntlets, and exploration", "parallel coverage, gauntlets, and exploration", "swarm description races");
  replaceEverywhere(files, swarm, "If the rule or that line is missing, use `claude-opus-5-5-high-fast`.",
    "If the rule or that line is missing, use the `implementation` role in `policies/models.json`.", "swarm worker default");
  replaceEverywhere(files, swarm, "For a model race, name each arm's model up front.", "For a measurement arm, name each arm's model and method up front.", "swarm model race");
  replaceEverywhere(files, swarm, "exact slice or race arm", "exact slice or measurement arm", "swarm race arm brief");
  replaceEverywhere(files, swarm, "and the race rule when used", "and the selection rule when a measurement arm was used", "swarm race rule report");
  replaceEverywhere(files, swarm,
    "Partition into slices, race N workers on identical briefs, or mix both. For a race or mixed shape, declare `first pass`, `rank all`, or `best-of` before spawning.",
    "Partition into independent slices, or mix slices with a declared measurement arm (the same probe run on named commits or models to compare numbers, never to build the same implementation twice). Design comparison belongs to **arena**, not swarm. For a mixed shape, declare `first pass`, `rank all`, or `best-of` before spawning, and say what the selection compares.",
    "swarm shapes");
  replaceEverywhere(files, swarm, "For a race, apply the selection rule declared up front.",
    "For a measurement arm, apply the selection rule declared up front to the measured numbers.", "swarm race rule");

  replaceEverywhere(files, "skills/blast-radius/SKILL.md",
    "6. For a big or wide change, run it as an `arena`. Ask more than one model the same question and merge the answers. Different models catch different real bugs.",
    "6. For a big or wide change, split the questions across swarm slices, one worker per question, and merge the evidence. Use `arena` only when the open question is a design choice, not to repeat the same implementation or review.",
    "blast-radius arena step");

  const help = "skills/kata-help/SKILL.md";
  replaceEverywhere(files, help, "| Get several attempts at one brief, merged into the best one | [`/arena`](../arena/SKILL.md) |",
    "| Compare independent design proposals before choosing a shape | [`/arena`](../arena/SKILL.md) |", "help arena row");
  replaceEverywhere(files, help, "| Run parallel checks over slices, or race workers, as cloud agents | [`/swarm`](../swarm/SKILL.md) |",
    "| Run parallel checks over independent slices, or a declared measurement arm, as cloud agents | [`/swarm`](../swarm/SKILL.md) |", "help swarm row");
  replaceEverywhere(files, help, "| Have different models review a diff and try to break it | [`/interrogate`](../interrogate/SKILL.md) |",
    "| Review a finished diff for spec fit and correctness | `review-gate` (dotfiles skill, not bundled in kata) |", "help review row");
  replaceEverywhere(files, help, "- `/deslop`, `control-cli`, and `control-ui` ship in the `cursor-team-kit` plugin.",
    "- `/deslop`, `control-cli`, and `control-ui` ship in the `cursor-team-kit` plugin.\n- `review-gate` is the dotfiles review skill kata delegates code review to; kata does not copy it.", "help external note");
  replaceEverywhere(files, help, "- `/arena` gives every worker the same brief and merges the best parts. `/swarm` splits work into slices or a race and returns one report.",
    "- `/arena` compares independent design proposals and merges the best parts into one design. `/swarm` splits work into independent slices (or a declared measurement arm) and returns one report.", "help close call arena");
  replaceEverywhere(files, help, "- `/interrogate` reviews the diff. `/blast-radius` looks for breakage outside the diff and proves the one fact that makes the change safe.",
    "- `review-gate` reviews the finished diff (Spec and Correctness lanes). `/blast-radius` looks for breakage outside the diff and proves the one fact that makes the change safe.", "help close call review");

  replaceEverywhere(files, "skills/kata-help/references/recipes.md",
    "- `/interrogate the whole branch, but skeptically. don't change anything yet. no nitpicks unless it's a real bug or regression.` Read the Dropped list too.",
    "- `review-gate the whole branch, with the frozen spec and acceptance criteria. skeptically. don't change anything yet. no nitpicks unless it's a real bug or regression.` Read the blocking findings too, and recheck fixes through the lane that raised them.",
    "recipes review");

  const setup = "skills/setup-kata/SKILL.md";
  replaceEverywhere(files, setup, "Older defaults put another Gemini model, then `gemini-4-neon-high`, in the panel seat. So in any rule, a `gemini-4-neon-high` entry, or a `gemini-4-*` entry other than `gemini-4-neon-*`, in a panel role (`arena runners`, `arena cross-judge pool`, `interrogate reviewers`) is an old default. Each one becomes `gemini-4-neon-xhigh`.",
    "Older defaults put another Gemini model, then an older Gemini neon slug at high, in the panel seat. So in any rule, an older Gemini neon entry below the detected neon slug's top level, in a panel role (`arena runners`, `arena cross-judge pool`) is an old default. Each one becomes the detected Gemini neon slug at its top level.", "setup old neon defaults");
  replaceEverywhere(files, setup, "each old slug becomes `claude-opus-5-5-high-fast`",
    "each old slug becomes `inherit-parent` unless a detected model of the same family exists, which setup confirms with the user", "setup old slug fallback");
  replaceEverywhere(files, setup, "So `medium` turns `claude-opus-5-5-xhigh-fast` into `claude-opus-5-5-high-fast` and `claude-opus-5-5-high-fast` into `claude-opus-5-5-medium-fast`, and `small` turns them into `claude-opus-5-5-medium-fast` and `claude-opus-5-5-low-fast`. Opus 5.5 always runs its `-fast` slug, so every Opus 5.5 value ends in `-fast`. Fable 5.2 and Gemini have no fast slug, so never write one. Gemini 4 Neon slugs run from `low` to `xhigh` with no `max` or `fast` slug, so its seat runs at `gemini-4-neon-xhigh`, its top slug. A Gemini 4 Neon entry in a panel role takes its own target, `xhigh` moved by the budget, so `large` keeps `gemini-4-neon-xhigh`, `medium` writes `gemini-4-neon-high`, and `small` writes `gemini-4-neon-medium`.",
    "So `medium` lowers an `xhigh` default to `high` and a `high` default to `medium`; `small` lowers two steps. Apply the same ladder to every real slug a role names, panel entries included, and never write a slug that was not detected. Keep a detected slug's `-fast` form where the harness uses one, apart from the effort token. A panel entry takes its role's target the same way.", "setup budget examples");
  replaceEverywhere(files, setup, "feature, refactoring: claude-opus-5-5-xhigh-fast\nbug-fix: claude-opus-5-5-xhigh-fast\nperf-issue: claude-opus-5-5-xhigh-fast\nhillclimb: claude-opus-5-5-xhigh-fast\njudgment and prose: claude-opus-5-5-xhigh-fast\narena runners: claude-fable-5-2-high, claude-opus-5-5-high-fast, gemini-4-neon-xhigh\narena cross-judge pool: claude-opus-5-5-high-fast, gemini-4-neon-xhigh\nswarm workers: claude-opus-5-5-high-fast",
    "feature, refactoring: inherit-parent\nbug-fix: inherit-parent\nperf-issue: inherit-parent\nhillclimb: inherit-parent\njudgment and prose: inherit-parent\narena runners: inherit-parent, inherit-parent\narena cross-judge pool: inherit-parent, inherit-parent\nswarm workers: inherit-parent", "setup shape defaults");
  replaceEverywhere(files, setup, "(`arena runners`, `arena cross-judge pool`, `interrogate reviewers`)", "(`arena runners`, `arena cross-judge pool`)", "setup panel roles second list");
  replaceEverywhere(files, setup, "For panel roles (arena runners, interrogate reviewers)", "For panel roles (arena runners)", "setup panel sentence");
  replaceEverywhere(files, setup, "interrogate reviewers: claude-fable-5-2-high, claude-opus-5-5-high-fast, gemini-4-neon-xhigh\n", "", "setup reviewers line");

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
  replaceEverywhere(files, guide01, "The defaults are the same as the `large` budget. Code, prose, and judgment run on Opus 5.5 at `xhigh` reasoning, and the review panels and swarm workers run at `high`. No role runs above `xhigh`. Outside a review panel, Fable 5.2 runs only when you name it for a task or after two Opus 5.5 runs of the same brief fail their check. `medium` lowers each role one level and `small` lowers it two, and both spend fewer tokens.",
    "The defaults inherit the parent model for every role (`policies/models.json`). Setup records the detected models you confirm, at the budget you pick: `large` keeps reasoning at the top level, `medium` lowers each role one level, and `small` lowers it two. A costlier model outside a panel runs only when you name it for a task or after two runs of the same brief at the profile model fail their check.", "guide01 defaults");
  replaceEverywhere(files, guide01, "You only override what you care about. A role with no line in the rule keeps the skill's default. To restore a default, delete that role's line. A rerun of `/setup-kata` keeps any role whose model differs from the default. When a default changes, a rule written before the change still pins the old default until you run `/setup-kata` again. That run replaces the old defaults it recognizes, tells you which, and keeps your other choices. To drop a pin it does not recognize, delete that role's line or the file first.",
    "You only override what you care about. A role with no line in the rule keeps its profile value, which is inherit unless `profiles.json` names one. To restore the profile value, delete that role's line. A rerun of `/setup-kata` keeps any role whose model you chose. When a profile default changes, a rule written before the change still pins the old choice until you run `/setup-kata` again. That run replaces the old defaults it recognizes, tells you which, and keeps your other choices. To drop a pin it does not recognize, delete that role's line or the file first.", "guide01 override paragraph");
  replaceEverywhere(files, guide01, "unless a race names a model for each arm", "unless a measurement arm names a model for each arm", "guide01 race arm");

  replaceEverywhere(files, "docs/guide/02-kata-mode.md", "(\"use /architect, then /arena, then /interrogate...\")",
    "(\"use /architect, then /arena, then review-gate...\")", "guide02 pitfall");
  const guide10 = "docs/guide/10-recipes-and-pitfalls.md";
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
  const fields = {};
  for (const line of agentMatch[1].split("\n")) {
    const field = line.match(/^([A-Za-z_-]+):(.*)$/);
    if (field) fields[field[1]] = field[2].trim();
  }
  const description = "Delegate subagent for code-writing and helper tasks spawned during a `/kata-mode` run. Use for delegates, not as the runner for `/kata-mode` itself. The brief states scoped (default) or full context; scoped briefs carry the task's spec, acceptance criteria, and linked leaves, full briefs read kata-mode in full first. Spawn a fresh `kata-agent` for each new task, and resume one only in the strict cases that kata-mode's Subagents section names.";
  setText(files, agentPath,
    `---\nname: kata-agent\ndescription: ${description}\nis_background: true\n---\n\n${KATA_AGENT_BODY}`);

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
