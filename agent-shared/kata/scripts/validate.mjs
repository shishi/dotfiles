#!/usr/bin/env node
// kata の生成物と設定を検証する。失敗は FAIL として列挙し、exit 1 で終える。
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, posix, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";
import { renamePath } from "./kata-transform.mjs";
import { matchComponent } from "./sync.mjs";

const KATA = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(KATA, "..", "..");
const arg = (name, fallback) => {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
};
const DIST = arg("--dist-root", join(KATA, "dist"));
const INVENTORY_PATH = arg("--inventory", join(KATA, "inventory.json"));
const UPSTREAM_DIR = arg("--upstream", join(REPO, "agent-shared", "pstack"));
const PROFILES_PATH = join(KATA, "profiles.json");

const problems = [];
const fail = (msg) => problems.push(msg);

function walk(dir) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir).flatMap((name) => {
    if (name === ".DS_Store" || name === "node_modules") return [];
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

const posixPath = (p) => relative(UPSTREAM_DIR, p).split("\\").join("/");
const readJson = (path) => JSON.parse(readFileSync(path, "utf8"));

// --- 棚卸しの完全性と採用コミットの一致 ---
const inventory = readJson(INVENTORY_PATH);
const upstreamMeta = readJson(join(KATA, "upstream.json"));
const profiles = readJson(PROFILES_PATH);
const pin = readFileSync(join(UPSTREAM_DIR, "UPSTREAM"), "utf8");
const pinCommit = pin.match(/\/tree\/([0-9a-f]{40})\/pstack/)?.[1];
if (pinCommit !== upstreamMeta.commit) fail(`UPSTREAM pin ${pinCommit} != upstream.json commit ${upstreamMeta.commit}`);
if (inventory.upstream?.commit !== upstreamMeta.commit) fail("inventory.json commit != upstream.json commit");
if (inventory.upstream?.version !== upstreamMeta.version) fail("inventory.json version != upstream.json version");
const pinVersion = pin.trim().split("\n").pop()?.trim();
if (pinVersion && upstreamMeta.version && pinVersion !== upstreamMeta.version) {
  fail(`UPSTREAM version ${pinVersion} != upstream.json version ${upstreamMeta.version}`);
}

const components = inventory.components ?? [];
const generatedInventory = { components: components.filter((c) => c.kataPath || c.upstreamPath).map((c) => ({
  ...c, upstreamPath: c.kataPath ?? renamePath(c.upstreamPath),
})) };
const covered = new Set();
const ids = new Set();
const upstreamPaths = new Set();
for (const path of walk(UPSTREAM_DIR)) {
  const rel = posixPath(path);
  const c = matchComponent(rel, inventory);
  if (!c) fail(`unclassified upstream component: ${rel}`);
  else covered.add(c.id);
}
for (const c of components) {
  if (ids.has(c.id)) fail(`duplicate inventory id: ${c.id}`);
  ids.add(c.id);
  if (c.upstreamPath && upstreamPaths.has(c.upstreamPath)) fail(`duplicate inventory upstream path: ${c.upstreamPath}`);
  if (c.upstreamPath) upstreamPaths.add(c.upstreamPath);
  if (c.upstreamPath && !covered.has(c.id)) fail(`inventory entry matches no upstream file: ${c.id} (${c.upstreamPath})`);
  if (!["inherit", "adapt", "replace", "exclude", "evaluate"].includes(c.strategy)) fail(`${c.id}: unknown strategy ${c.strategy}`);
  if (c.strategy === "evaluate") fail(`${c.id}: strategy evaluate is unresolved`);
  for (const field of ["callers", "callees", "dependencies", "autoTrigger", "model", "harness", "realization", "verification"]) {
    if (!(field in c)) fail(`${c.id}: inventory missing field ${field}`);
  }
  if (c.realization && (typeof c.realization.claude !== "string" || typeof c.realization.codex !== "string" || typeof c.realization.common !== "string")) {
    fail(`${c.id}: inventory realization needs common/claude/codex strings`);
  }
  for (const side of ["claude", "codex"]) {
    const target = c.realization?.[side];
    if (typeof target === "string" && target.startsWith("dist/")) {
      const first = target.split(";")[0].trim();
      if (!existsSync(join(DIST, first.slice("dist/".length)))) fail(`${c.id}: inventory realization.${side} path does not exist: ${first}`);
    }
  }
}
for (const c of components.filter(({ kind }) => kind === "playbook" || kind === "script")) {
  if (!Array.isArray(c.callers) || c.callers.length === 0 || !Array.isArray(c.callees)) {
    fail(`${c.id}: inventory needs caller and callee lists`);
    continue;
  }
  for (const dependency of [...c.callers, ...c.callees]) {
    if (!ids.has(dependency)) fail(`${c.id}: unknown inventory dependency ${dependency}`);
  }
}

// --- プロファイルの検証 ---
const STATES = ["enabled", "adapted", "disabled", "inherit"];
const HARNESSES = ["claude", "codex"];
const EFFORTS = {
  claude: ["inherit", "low", "medium", "high", "xhigh", "max"],
  codex: ["inherit", "low", "medium", "high", "xhigh", "max", "ultra"],
};
const MODELS = {
  claude: /^(?:inherit|opus|sonnet|haiku|fable)$/,
  codex: /^(?:inherit|sol|astra|luna|terra|(?:gpt|codex)-[a-z0-9]+(?:[.-][a-z0-9]+)*)$/,
};
function checkModelSettings(label, settings, harnesses) {
  for (const harness of harnesses) {
    if (typeof settings.model !== "string" || !MODELS[harness].test(settings.model)) {
      fail(`${label}: unsupported ${harness} model ${settings.model}`);
    }
    if (!EFFORTS[harness].includes(settings.reasoning)) {
      fail(`${label}: unsupported ${harness} effort ${settings.reasoning}`);
    }
  }
}

if (!["scoped", "full"].includes(profiles.context?.default)) fail("profiles context.default must be scoped or full");
for (const mode of ["scoped", "full"]) {
  if (!Array.isArray(profiles.context?.modes) || !profiles.context.modes.includes(mode)) {
    fail(`profiles context.modes missing ${mode}`);
  }
}
const roles = profiles.models?.roles ?? {};
for (const role of ["architecture", "implementation", "research", "verification"]) {
  if (!roles[role]) fail(`profiles models.roles missing ${role}`);
}
for (const [role, settings] of Object.entries(roles)) {
  if (settings?.harness === "inherit") checkModelSettings(`role ${role}`, settings, HARNESSES);
  else if (HARNESSES.includes(settings?.harness)) checkModelSettings(`role ${role}`, settings, [settings.harness]);
  else fail(`role ${role}: bad harness ${settings?.harness}`);
}
const rawCandidates = profiles.models?.arena?.candidates;
const candidates = Array.isArray(rawCandidates) ? rawCandidates : [];
if (candidates.length < 2) fail("profiles arena.candidates must default to at least 2");
for (const [index, settings] of candidates.entries()) {
  if (HARNESSES.includes(settings?.harness)) checkModelSettings(`arena candidate ${index + 1}`, settings, [settings.harness]);
  else fail(`arena candidate ${index + 1}: bad harness ${settings?.harness}`);
}
for (const [harness, settings] of Object.entries(profiles.models?.arena?.judge ?? {})) {
  if (HARNESSES.includes(harness) && settings) checkModelSettings(`arena judge ${harness}`, settings, [harness]);
  else fail(`arena judge: bad harness or settings ${harness}`);
}
for (const harness of HARNESSES) {
  if (!candidates.some((c) => c?.harness === harness)) fail(`profiles arena.candidates missing harness ${harness}`);
  const defaults = profiles.models?.harnessDefaults?.[harness];
  if (defaults) checkModelSettings(`${harness} defaults`, defaults, [harness]);
}
const upstreamPrinciples = new Set(
  components.filter((c) => c.kind === "principle").map((c) => c.upstreamPath.split("/")[1]),
);
const principles = profiles.principles ?? {};
if (!STATES.includes(principles.default) || principles.default === "adapted") {
  fail(`profiles principles.default must be enabled, disabled, or inherit`);
}
const validPrincipleSetting = (value) =>
  (STATES.includes(value) && value !== "adapted") ||
  (value?.state === "adapted" && typeof value.guidance === "string" && Boolean(value.guidance.trim()));
for (const [key, value] of Object.entries(principles.overrides ?? {})) {
  if (!upstreamPrinciples.has(key)) fail(`profiles principles override for unknown principle ${key}`);
  if (!validPrincipleSetting(value)) fail(`profiles principles override ${key}: invalid setting`);
}
for (const [stack, overrides] of Object.entries(principles.stacks ?? {})) {
  for (const [key, value] of Object.entries(overrides)) {
    if (!upstreamPrinciples.has(key)) fail(`profiles principles stack ${stack}: unknown principle ${key}`);
    if (!validPrincipleSetting(value)) fail(`profiles principles stack ${stack} ${key}: invalid setting`);
  }
}

// --- 生成物の検証 ---
const URL_RE = /https?:\/\/[^\s)'"]+/g;
const BINARY_EXT = /\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|xz|bz2|woff2?|ttf|otf|mp[34]|wasm|pyc)$/i;
const LINK = /\]\(([^)\s]+)\)/g;
const SLUG_RE = /\b(?:claude-(?:opus|sonnet|fable|haiku)-\d|gpt-\d|gemini-\d|grok-\d)/;

function isTextContent(rel, bytes) {
  if (rel.endsWith("LICENSE")) return true;
  if (BINARY_EXT.test(rel)) return false;
  return !bytes.subarray(0, 8000).includes(0);
}

function frontmatterName(text) {
  const fm = text.match(/^---\n([\s\S]*?)\n---/)?.[1] ?? "";
  return fm.match(/^name:\s*(.*)$/m)?.[1]?.trim().replace(/^(["'])(.*)\1$/, "$2");
}

function checkPlugin(label, pluginDir) {
  if (!existsSync(pluginDir)) {
    fail(`${label}: dist missing at ${pluginDir}`);
    return;
  }
  const files = walk(pluginDir).map((p) => `${relative(pluginDir, p).split("\\").join("/")}`);
  const fileSet = new Set(files);
  const has = (p) => fileSet.has(p) || files.some((f) => f.startsWith(`${p}/`));

  // Skill の棚卸し照合: 維持・適応対象は存在し、frontmatter 名がフォルダ名と一致する。
  for (const c of components) {
    if (!["skill", "principle"].includes(c.kind) || ["exclude", "replace"].includes(c.strategy)) continue;
    if (c.kataPath && !has(c.kataPath)) fail(`${label}: inventory skill missing in dist: ${c.id}`);
  }
  const skillDirs = readdirSync(join(pluginDir, "skills"), { withFileTypes: true })
    .filter((d) => d.isDirectory()).map((d) => d.name);
  for (const dir of skillDirs) {
    const skillPath = join(pluginDir, "skills", dir, "SKILL.md");
    if (!existsSync(skillPath)) { fail(`${label}: skills/${dir} has no SKILL.md`); continue; }
    const name = frontmatterName(readFileSync(skillPath, "utf8"));
    if (name !== dir) fail(`${label}: skills/${dir}/SKILL.md name is ${JSON.stringify(name)}`);
    const component = components.find((c) => c.kataPath === `skills/${dir}` && !["exclude", "replace"].includes(c.strategy));
    if (!component) fail(`${label}: dist skill not in inventory: ${dir}`);
  }
  for (const file of files) {
    const component = matchComponent(file, generatedInventory);
    if (["exclude", "replace"].includes(component?.strategy)) fail(`${label}: excluded inventory path in dist: ${file}`);
  }

  // 棚卸し上の成果物 (skill/guide/agent/license 等) が両プラグインに存在すること。
  for (const c of components) {
    if (!c.kataPath || c.strategy === "exclude" || c.strategy === "replace") continue;
    if (c.kind === "external-skill") continue;
    if (c.harness === "claude" && label !== "claude") continue;
    if (c.harness === "codex" && label !== "codex") continue;
    if (!has(c.kataPath)) fail(`${label}: inventory kataPath missing: ${c.id} -> ${c.kataPath}`);
  }
  if (files.some((f) => f.includes("__pycache__") || f.endsWith(".pyc"))) fail(`${label}: cache files must not ship in dist`);

  // 本文の残存参照と kata 方針の標識。
  for (const rel of files) {
    const bytes = readFileSync(join(pluginDir, rel));
    if (/^skills\/statechart\/scripts\/test\/.+\.out$/.test(rel)) continue;
    if (!isTextContent(rel, bytes)) continue;
    const raw = bytes.toString("utf8");
    const text = raw.replace(URL_RE, "");
    if (/interrogate/i.test(text)) fail(`${label}: ${rel}: interrogate remains`);
    const inAdapter = rel.startsWith("docs/harness/");
    const isReadme = rel === "README.md";
    const isUpstreamMeta = rel === "policies/upstream.json";
    if (!inAdapter && !isReadme && rel !== "LICENSE" && !isUpstreamMeta) {
      if (/poteto/i.test(text)) fail(`${label}: ${rel}: poteto remains`);
      if (/(?:^|[^A-Za-z])pstack|pstack(?=[A-Z])/i.test(text)) fail(`${label}: ${rel}: pstack remains`);
    }
    if ((rel.startsWith("skills/") || rel.startsWith("agents/") || rel.startsWith("docs/guide/")) && SLUG_RE.test(text)) {
      fail(`${label}: ${rel}: concrete model slug remains in a common skill/agent/guide`);
    }
    if ((rel === "skills/swarm/SKILL.md" || rel.startsWith("docs/guide/")) && /\braces?\b/i.test(raw)) {
      fail(`${label}: ${rel}: race wording remains`);
    }
    if (rel.endsWith(".md")) {
      for (const [, href] of raw.matchAll(LINK)) {
        const target = href.replace(/[#?].*/, "");
        if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target)) continue;
        const resolved = posix.join(posix.dirname(rel), target).replace(/\/$/, "");
        if (resolved.split("/")[0] === "..") continue;
        if (!has(resolved)) fail(`${label}: ${rel} links to ${href}, which is not in the plugin`);
      }
    }
  }

  const read = (rel) => (existsSync(join(pluginDir, rel)) ? readFileSync(join(pluginDir, rel), "utf8") : "");
  const arena = read("skills/arena/SKILL.md");
  if (!arena.includes("## Design only")) fail(`${label}: arena is not restricted to designs`);
  if (!arena.includes("No candidate builds the full implementation")) fail(`${label}: arena must forbid building competing implementations`);
  const mode = read("skills/kata-mode/SKILL.md");
  for (const marker of ["review-gate", "## Spec and acceptance criteria", "context: scoped", "workflow.md#resolve-a-principle"]) {
    if (!mode.includes(marker)) fail(`${label}: kata-mode missing ${marker}`);
  }
  const agent = read("agents/kata-agent.md");
  for (const marker of ["scoped", "full"]) {
    if (!agent.includes(marker)) fail(`${label}: kata-agent missing context mode ${marker}`);
  }
  if (/claude-(opus|sonnet|fable|haiku)-[0-9]/.test(agent)) fail(`${label}: kata-agent carries a versioned model slug`);

  // policies の反映。
  try {
    const models = JSON.parse(read("policies/models.json"));
    const { context, measurement, models: roles } = profiles;
    if (!isDeepStrictEqual(models, { context, measurement, models: roles })) {
      fail(`${label}: policies/models.json does not match profiles.json`);
    }
  } catch {
    fail(`${label}: policies/models.json missing or invalid`);
  }
  try {
    const princ = JSON.parse(read("policies/principles.json"));
    if (!isDeepStrictEqual(princ, principles)) fail(`${label}: policies/principles.json does not match profiles.json`);
  } catch {
    fail(`${label}: policies/principles.json missing or invalid`);
  }
  try {
    const meta = JSON.parse(read("policies/upstream.json"));
    if (!isDeepStrictEqual(meta, upstreamMeta)) fail(`${label}: policies/upstream.json does not match the adopted pin`);
  } catch {
    fail(`${label}: policies/upstream.json missing or invalid`);
  }
  for (const tool of ["tools/kata-record.py", "tools/kata-usage.py"]) {
    if (!existsSync(join(pluginDir, tool))) fail(`${label}: ${tool} missing`);
  }
  if (!read("docs/harness/workflow.md")) fail(`${label}: docs/harness/workflow.md missing`);
  try {
    const hooks = JSON.parse(read("hooks/hooks.json")).hooks;
    const root = label === "claude" ? "CLAUDE_PLUGIN_ROOT" : "PLUGIN_ROOT";
    const expected = `python3 "\${${root}}/tools/kata-record.py" --hook ${label}`;
    for (const event of ["Stop", "SubagentStart", "SubagentStop"]) {
      if (!hooks?.[event]?.some(({ matcher, hooks }) =>
        !matcher && hooks?.some(({ type, command }) => type === "command" && command === expected))) {
        fail(`${label}: hooks/hooks.json does not run the recorder for ${event}`);
      }
    }
  } catch {
    fail(`${label}: hooks/hooks.json missing or invalid`);
  }
}

const claudeDir = join(DIST, "claude");
const codexDir = join(DIST, "codex");
const codexPluginDir = join(codexDir, "plugins", "kata");
checkPlugin("claude", claudeDir);
checkPlugin("codex", codexPluginDir);

try {
  const m = JSON.parse(readFileSync(join(claudeDir, ".claude-plugin/plugin.json"), "utf8"));
  if (m.name !== "kata") fail(`claude manifest name is ${JSON.stringify(m.name)}, not kata`);
} catch { fail("claude manifest missing or invalid"); }
try {
  const m = JSON.parse(readFileSync(join(codexPluginDir, ".codex-plugin/plugin.json"), "utf8"));
  if (m.name !== "kata") fail(`codex manifest name is ${JSON.stringify(m.name)}, not kata`);
  const agentsDir = join(codexDir, "agents");
  for (const name of ["kata-agent", "comment-sicko"]) {
    const p = join(agentsDir, `${name}.toml`);
    if (!existsSync(p)) { fail(`codex agents/${name}.toml missing`); continue; }
    const t = readFileSync(p, "utf8");
    if (!t.includes(`name = "${name}"`)) fail(`codex agents/${name}.toml has wrong name`);
    if (!t.includes("developer_instructions")) fail(`codex agents/${name}.toml has no developer_instructions`);
  }
  if (existsSync(join(agentsDir, "poteto-agent.toml"))) fail("codex agents/poteto-agent.toml must not exist");
  const kataToml = existsSync(join(agentsDir, "kata-agent.toml")) ? readFileSync(join(agentsDir, "kata-agent.toml"), "utf8") : "";
  if (/claude-(opus|sonnet|fable|haiku)-[0-9]/.test(kataToml)) fail("codex kata-agent.toml carries a versioned model slug");
  if (!kataToml.includes("scoped")) fail("codex kata-agent.toml missing scoped context mode");
  for (const name of readdirSync(agentsDir).filter((n) => n.endsWith(".toml"))) {
    const text = readFileSync(join(agentsDir, name), "utf8");
    if (SLUG_RE.test(text)) fail(`codex agents/${name} carries a concrete model slug`);
    if (!text.includes(`name = "${name.slice(0, -5)}"`)) fail(`codex agents/${name} name does not match its file name`);
  }
} catch { fail("codex manifest missing or invalid"); }

// marketplace.json の検証。
try {
  const mp = JSON.parse(readFileSync(join(claudeDir, ".claude-plugin/marketplace.json"), "utf8"));
  if (mp.name !== "kata-local") fail(`claude marketplace name is ${JSON.stringify(mp.name)}`);
  const entry = mp.plugins?.[0];
  if (!entry || entry.name !== "kata" || entry.source !== "./") fail("claude marketplace plugin entry must be kata at ./");
  if (!existsSync(join(claudeDir, ".claude-plugin/plugin.json"))) fail("claude marketplace source ./ has no plugin manifest");
} catch { fail("claude marketplace.json missing or invalid"); }
try {
  const mp = JSON.parse(readFileSync(join(codexDir, ".agents/plugins/marketplace.json"), "utf8"));
  if (mp.name !== "kata-codex") fail(`codex marketplace name is ${JSON.stringify(mp.name)}`);
  const entry = mp.plugins?.[0];
  if (!entry || entry.name !== "kata" || entry.source?.path !== "./plugins/kata") fail("codex marketplace plugin entry must be kata at ./plugins/kata");
  if (!existsSync(join(codexDir, "plugins/kata/.codex-plugin/plugin.json"))) fail("codex marketplace source ./plugins/kata has no plugin manifest");
} catch { fail("codex marketplace.json missing or invalid"); }

// Codex agent TOML の実パース (python3 tomllib)。
try {
  const script = [
    "import sys, tomllib",
    "for path in sys.argv[1:]:",
    "    d = tomllib.load(open(path, 'rb'))",
    "    assert set(d) >= {'name', 'description', 'developer_instructions'}, path",
  ].join("\n");
  const agentTomls = readdirSync(join(codexDir, "agents")).filter((n) => n.endsWith(".toml"))
    .map((n) => join(codexDir, "agents", n));
  if (agentTomls.length === 0) throw new Error("no Codex agent TOML found");
  execFileSync("python3", ["-c", script, ...agentTomls], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
} catch (e) {
  fail(`codex agent TOML does not parse: ${String(e.stderr ?? e.message).slice(0, 400)}`);
}

// Antigravity 版 (存在するとき)。
{
  const agyPlugin = join(KATA, "..", "kata-antigravity", "plugin");
  if (existsSync(agyPlugin)) {
    try {
      const m = JSON.parse(readFileSync(join(agyPlugin, "plugin.json"), "utf8"));
      if (m.name !== "kata") fail(`antigravity manifest name is ${JSON.stringify(m.name)}, not kata`);
    } catch { fail("antigravity manifest missing or invalid"); }
    const agySkills = new Set(readdirSync(join(agyPlugin, "skills"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name));
    const claudeSkills = new Set(readdirSync(join(claudeDir, "skills"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name));
    for (const name of claudeSkills) {
      if (!agySkills.has(name)) fail(`antigravity plugin missing skill: ${name}`);
    }
  }
}

// OpenCode 版 (存在するとき)。
{
  const ocDir = join(DIST, "opencode");
  if (existsSync(ocDir)) {
    const ocSkills = new Set(readdirSync(join(ocDir, "skills"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name));
    const claudeSkills = new Set(readdirSync(join(claudeDir, "skills"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name));
    for (const name of claudeSkills) {
      if (!ocSkills.has(name)) fail(`opencode dist missing skill: ${name}`);
    }
    const ocAgent = join(ocDir, "agent", "kata-agent.md");
    if (!existsSync(ocAgent) || !readFileSync(ocAgent, "utf8").includes("mode: subagent")) {
      fail("opencode dist agent/kata-agent.md missing or not a subagent");
    }
  }
}

if (problems.length > 0) {
  for (const p of problems) console.log(`FAIL ${p}`);
  process.exit(1);
}
console.log(`kata validate passed: ${components.length} inventory components, both plugins checked.`);
