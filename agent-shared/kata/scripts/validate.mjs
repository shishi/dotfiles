#!/usr/bin/env node
// kata の生成物と設定を検証する。失敗は FAIL として列挙し、exit 1 で終える。
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, posix, relative } from "node:path";
import { fileURLToPath } from "node:url";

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
const pinVersion = pin.trim().split("\n").pop()?.trim();
if (pinVersion && upstreamMeta.version && pinVersion !== upstreamMeta.version) {
  fail(`UPSTREAM version ${pinVersion} != upstream.json version ${upstreamMeta.version}`);
}

const components = inventory.components ?? [];
const matchComponent = (rel) => {
  let best = null;
  for (const c of components) {
    if (!c.upstreamPath) continue;
    if (rel === c.upstreamPath || rel.startsWith(`${c.upstreamPath}/`)) {
      if (!best || c.upstreamPath.length > best.upstreamPath.length) best = c;
    }
  }
  return best;
};
const covered = new Set();
for (const path of walk(UPSTREAM_DIR)) {
  const rel = posixPath(path);
  const c = matchComponent(rel);
  if (!c) fail(`unclassified upstream component: ${rel}`);
  else covered.add(c.id);
}
for (const c of components) {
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
      if (!existsSync(join(KATA, first))) fail(`${c.id}: inventory realization.${side} path does not exist: ${first}`);
    }
  }
}

// --- プロファイルの検証 ---
const STATES = ["enabled", "adapted", "disabled", "inherit"];
const HARNESSES = ["claude", "codex", "inherit"];
if (profiles.context?.default !== "scoped") fail("profiles context.default must be scoped");
for (const mode of ["scoped", "full"]) {
  if (!profiles.context?.modes?.includes(mode)) fail(`profiles context.modes missing ${mode}`);
}
const roles = profiles.models?.roles ?? {};
for (const role of ["architecture", "implementation", "research", "verification"]) {
  const r = roles[role];
  if (!r) { fail(`profiles models.roles missing ${role}`); continue; }
  if (!HARNESSES.includes(r.harness)) fail(`role ${role}: bad harness ${r.harness}`);
  if (!r.model || !r.reasoning) fail(`role ${role}: model/reasoning required`);
}
const candidates = profiles.models?.arena?.candidates ?? [];
if (candidates.length < 2) fail("profiles arena.candidates must default to at least 2");
for (const h of ["claude", "codex"]) {
  if (!candidates.some((c) => c.harness === h)) fail(`profiles arena.candidates missing harness ${h}`);
}
const upstreamPrinciples = new Set(
  components.filter((c) => c.kind === "principle").map((c) => c.upstreamPath.split("/")[1]),
);
const principles = profiles.principles ?? {};
if (!STATES.includes(principles.default)) fail(`profiles principles.default is ${principles.default}`);
for (const [key, value] of Object.entries(principles.overrides ?? {})) {
  if (!upstreamPrinciples.has(key)) fail(`profiles principles override for unknown principle ${key}`);
  if (!STATES.includes(value)) fail(`profiles principles override ${key}: bad state ${value}`);
}
for (const [stack, overrides] of Object.entries(principles.stacks ?? {})) {
  for (const [key, value] of Object.entries(overrides)) {
    if (!upstreamPrinciples.has(key)) fail(`profiles principles stack ${stack}: unknown principle ${key}`);
    if (!STATES.includes(value)) fail(`profiles principles stack ${stack} ${key}: bad state ${value}`);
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
    if (!["skill", "principle"].includes(c.kind)) continue;
    if (c.kataPath && !has(c.kataPath)) fail(`${label}: inventory skill missing in dist: ${c.id}`);
  }
  const skillDirs = readdirSync(join(pluginDir, "skills"), { withFileTypes: true })
    .filter((d) => d.isDirectory()).map((d) => d.name);
  for (const dir of skillDirs) {
    const skillPath = join(pluginDir, "skills", dir, "SKILL.md");
    if (!existsSync(skillPath)) { fail(`${label}: skills/${dir} has no SKILL.md`); continue; }
    const name = frontmatterName(readFileSync(skillPath, "utf8"));
    if (name !== dir) fail(`${label}: skills/${dir}/SKILL.md name is ${JSON.stringify(name)}`);
    const component = components.find((c) => c.kataPath === `skills/${dir}`);
    if (!component) fail(`${label}: dist skill not in inventory: ${dir}`);
  }
  if (skillDirs.includes("interrogate")) fail(`${label}: skills/interrogate must not exist`);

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
  for (const marker of ["review-gate", "## Spec and acceptance criteria", "context: scoped", ".kata/principles.json"]) {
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
    const cand = models?.models?.arena?.candidates ?? [];
    for (const h of ["claude", "codex"]) {
      if (!cand.some((c) => c.harness === h)) fail(`${label}: policies/models.json arena candidates missing ${h}`);
    }
    if (models?.context?.default !== "scoped") fail(`${label}: policies/models.json context.default must be scoped`);
  } catch {
    fail(`${label}: policies/models.json missing or invalid`);
  }
  try {
    const princ = JSON.parse(read("policies/principles.json"));
    for (const key of Object.keys(princ.overrides ?? {})) {
      if (!skillDirs.includes(key)) fail(`${label}: policies/principles.json override for missing skill ${key}`);
    }
  } catch {
    fail(`${label}: policies/principles.json missing or invalid`);
  }
  for (const tool of ["tools/kata-record.py", "tools/kata-usage.py"]) {
    if (!existsSync(join(pluginDir, tool))) fail(`${label}: ${tool} missing`);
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

if (problems.length > 0) {
  for (const p of problems) console.log(`FAIL ${p}`);
  process.exit(1);
}
console.log(`kata validate passed: ${components.length} inventory components, both plugins checked.`);
