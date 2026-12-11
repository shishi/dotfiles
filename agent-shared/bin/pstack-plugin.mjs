import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, posix, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
export const PSTACK = join(ROOT, "agent-shared", "pstack");
const SKILLS = join(PSTACK, "skills");
const GUIDE = "docs/guide";
const GITHUB = "https://github.com/cursor/plugins";
const LINK = /\]\(([^)\s]+)\)/g;
export const isStatechartFixture = (path) => /^skills\/statechart\/scripts\/test\/(?:corpus|grid)\/.+\.out$/.test(path);

const upstream = readFileSync(join(PSTACK, "UPSTREAM"), "utf8");
export const SHA = upstream.match(/\/tree\/([0-9a-f]{40})\/pstack/)?.[1];
if (!SHA) {
  console.log("FAIL agent-shared/pstack/UPSTREAM has no pinned commit");
  process.exit(1);
}

// 上流の generate-pstack-harness-trees.mjs と同じ一覧。上流で増えたら同じ変更を入れる。
const TERMS = [
  { key: "`Task`", re: /`Task`|\bTask (tool|subagent|call)/ },
  { key: "`AskQuestion`", re: /AskQuestion/ },
  { key: "todolist", re: /\btodo ?list\b/i },
  { key: "generalPurpose", re: /generalPurpose/ },
  { key: "poteto-agent", re: /poteto-agent/ },
  { key: "comment-sicko", re: /comment-sicko/ },
  { key: "`readonly: true`", re: /readonly: (true|false)|readonly\/Ask/ },
  { key: "`environment: \"cloud\"`", re: /environment: "(cloud|local)"/ },
  { key: "cloud_base_branch", re: /cloud_base_branch/ },
  { key: "`run_in_background: true`", re: /run_in_background/ },
  { key: "`resume`", re: /`resume`/ },
  { key: "`file_attachments`", re: /file_attachments/ },
  { key: "claude-", re: /\bclaude-[a-z]+-\d/ },
  { key: "grok-", re: /\bgrok-\d/ },
  { key: "gpt-", re: /\bgpt-\d/ },
  { key: "inherit-parent", re: /inherit-parent/ },
  { key: "pstack-models.mdc", re: /pstack-models\.mdc/ },
  { key: ".cursor/skills/", re: /\.cursor\/skills/ },
  { key: "~/.cursor/plugins/", re: /\.cursor\/plugins|\.cursor-plugin/ },
  { key: ".cursor/rules/", re: /\.cursor\/rules|always-applied rule/ },
  { key: "agent-transcripts", re: /agent-transcripts|\.cursor\/projects/ },
  { key: "Cursor-only features", re: /Bugbot|Cursor [Aa]utomation|cursor\.(sh|com)\/automations|[Cc]loud [Aa]gent|built-in PR tool/ },
];
const ROUTE_KEY = "Run another pstack skill";
const SKILL_NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

const posixPath = (path) => path.split(sep).join("/");
const lf = (text) => text.replace(/\r\n/g, "\n");

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    if (name === ".DS_Store" || name === "node_modules") return [];
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

export function frontmatter(text) {
  const match = lf(text).match(/^---\n([\s\S]*?)\n---\n?/);
  const fields = {};
  for (const line of (match?.[1] ?? "").split("\n")) {
    const field = line.match(/^([A-Za-z_-]+):(.*)$/);
    if (field) fields[field[1]] = field[2].trim().replace(/^(["'])(.*)\1$/, "$2");
  }
  return { fields, body: match ? lf(text).slice(match[0].length) : lf(text) };
}

function classify(skill, skills, includeUpstream) {
  const dir = join(SKILLS, skill);
  const others = skills.filter((name) => name !== skill && SKILL_NAME.test(name)).join("|");
  const route = new RegExp(`the \\*\\*(?<bold>${others})\\*\\* skill|\`/(?<command>${others})\``, "g");
  const linksToSkill = (line, name) => line.includes(`(../${name}/`);
  const namesBareSkill = (line) =>
    [...line.matchAll(route)].some(({ groups }) => !linksToSkill(line, groups.bold ?? groups.command));
  const usesCursorNames = new Set();
  for (const path of walk(dir).filter((path) => path.endsWith(".md"))) {
    if (!includeUpstream(posixPath(relative(PSTACK, path)))) continue;
    const text = lf(readFileSync(path, "utf8"));
    for (const term of TERMS) if (term.re.test(text)) usesCursorNames.add(term.key);
    if (text.split("\n").some(namesBareSkill)) usesCursorNames.add(ROUTE_KEY);
  }
  const text = lf(readFileSync(join(dir, "SKILL.md"), "utf8"));
  const wrap = usesCursorNames.size > 0 && /^# /m.test(text);
  const { fields } = frontmatter(text);
  return { usesCursorNames, wrap, manualOnly: fields["disable-model-invocation"] === "true", name: fields.name };
}

// The pstack-relative path that a relative link in `from` points at, if that path exists upstream or in the plugin.
function resolve(from, href, files) {
  const target = href.replace(/[#?].*/, "");
  if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target)) return undefined;
  const path = posix.join(posix.dirname(from), target).replace(/\/$/, "");
  return existsSync(join(PSTACK, path)) || (files && has(files, path)) ? path : undefined;
}

function has(files, path) {
  return files.has(path) || [...files.keys()].some((key) => key.startsWith(`${path}/`));
}

export function text(content) {
  return Buffer.from(content);
}

export function renderPlugin(harness, adaptFiles, generatedAdapter, { includeUpstream = (path) => !isStatechartFixture(path) } = {}) {
  const slug = harness.toLowerCase().replace(/\s+/g, "-");
  const adapterPath = `docs/harness/${slug}.md`;
  const adapter = generatedAdapter ?? lf(readFileSync(join(ROOT, "agent-shared", `pstack-${slug}`, `${slug}.md`), "utf8"));
  const problems = [];
  const users = new Map();
  const skills = readdirSync(SKILLS).filter((name) =>
    includeUpstream(`skills/${name}/SKILL.md`) && existsSync(join(SKILLS, name, "SKILL.md")));
  const includedClasses = new Map(skills.map((skill) => [skill, classify(skill, skills, includeUpstream)]));
  for (const [skill, { usesCursorNames, wrap, name }] of includedClasses) {
    if (usesCursorNames.size > 0 && !wrap) problems.push(`skills/${skill}/SKILL.md uses Cursor names but has no H1`);
    for (const key of usesCursorNames) users.set(key, [...(users.get(key) ?? []), skill]);
    if (name !== skill) problems.push(`skills/${skill}/SKILL.md has name ${JSON.stringify(name ?? "")}, not its folder name ${skill}`);
    if (!SKILL_NAME.test(skill) || skill.length > 64) problems.push(`skills/${skill} is not lowercase words joined by hyphens, at most 64 characters`);
    if (harness === "Codex" && existsSync(join(SKILLS, skill, "agents", "openai.yaml"))) problems.push(`skills/${skill}/agents/openai.yaml already exists upstream`);
  }
  for (const [key, using] of users) {
    if (!adapter.includes(key)) problems.push(`${harness} adapter has no row for ${key}, used by ${using.join(", ")}`);
  }
  for (const problem of problems) console.log(`FAIL ${problem}`);
  if (problems.length > 0) process.exit(1);

  const copies = [
    ...walk(SKILLS),
    ...walk(join(PSTACK, "agents")),
    ...walk(join(PSTACK, GUIDE)),
    join(PSTACK, "README.md"),
    join(PSTACK, "LICENSE"),
  ];
  const files = new Map();
  for (const path of copies) {
    const rel = posixPath(relative(PSTACK, path));
    if (includeUpstream(rel)) files.set(rel, readFileSync(path));
  }
  files.set(adapterPath, text(adapter));
  const line =
    `In ${harness}, read [the ${harness} adapter](../../${adapterPath}) once per session before you follow this skill. ` +
    `It maps the Cursor names in pstack skills to ${harness}.`;
  for (const [skill, { wrap }] of includedClasses) {
    const path = `skills/${skill}/SKILL.md`;
    if (wrap) files.set(path, text(lf(files.get(path).toString("utf8")).replace(/^(# .*)\n+/m, `$1\n\n${line}\n\n`)));
  }
  adaptFiles(files, JSON.parse(readFileSync(join(PSTACK, "plugin.json"), "utf8")), includedClasses);
  for (const [path, bytes] of files) {
    if (!path.endsWith(".md")) continue;
    const rewritten = bytes.toString("utf8").replace(LINK, (link, href) => {
      const target = resolve(path, href);
      if (!target || target.split("/")[0] === ".." || has(files, target)) return link;
      const kind = statSync(join(PSTACK, target)).isDirectory() ? "tree" : "blob";
      return `](${GITHUB}/${kind}/${SHA}/pstack/${target}${href.slice(href.search(/[#?]|$/))})`;
    });
    files.set(path, text(rewritten));
  }
  const dangling = [];
  for (const [path, bytes] of files) {
    if (!path.endsWith(".md")) continue;
    for (const [, href] of bytes.toString("utf8").matchAll(LINK)) {
      const target = href.replace(/[#?].*/, "");
      if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target)) continue;
      const resolved = posix.join(posix.dirname(path), target).replace(/\/$/, "");
      if (resolved.split("/")[0] === "..") continue;
      if (!has(files, resolved)) dangling.push(`${path} links to ${href}, which is not in the plugin`);
    }
  }
  for (const link of dangling) console.log(`FAIL ${link}`);
  if (dangling.length > 0) process.exit(1);

  return files;
}

const isText = (path) => /\.(md|json|ya?ml|toml|ts|js|mjs|sh|txt)$|LICENSE$/.test(path);
const same = (path, want, have) => (isText(path) ? lf(want.toString("utf8")) === lf(have.toString("utf8")) : want.equals(have));

export function syncGenerated(harness, dir, plugin, { prefix = "", support = new Map(), external = new Map(), exact = false, command, executable: extraExecutable = new Set() } = {}) {
  const outputs = new Map([...support].map(([path, bytes]) => [join(dir, path), bytes]));
  const executable = new Set([...extraExecutable].map((path) => join(dir, prefix, path)));
  for (const [path, bytes] of plugin) {
    const destination = join(dir, prefix, path);
    outputs.set(destination, bytes);
    const source = join(PSTACK, path);
    if (process.platform !== "win32" && existsSync(source) && (statSync(source).mode & 0o111)) executable.add(destination);
  }
  for (const [path, bytes] of external) outputs.set(path, bytes);
  if (process.argv.includes("--check")) {
    const onDisk = new Map(existsSync(dir) ? walk(dir).map((path) => [path, readFileSync(path)]) : []);
    for (const path of external.keys()) if (existsSync(path)) onDisk.set(path, readFileSync(path));
    const drifted = [...new Set([...outputs.keys(), ...onDisk.keys()])].sort().filter((path) => {
      const [want, have] = [outputs.get(path), onDisk.get(path)];
      if (!want || !have) return true;
      const matches = exact ? want.equals(have) : same(path, want, have);
      return !matches || (executable.has(path) && !(statSync(path).mode & 0o111));
    });
    for (const path of drifted.slice(0, 20)) console.log(posixPath(relative(ROOT, path)));
    if (drifted.length > 0) {
      const run = command ?? "node agent-shared/bin/pstack-" + harness.toLowerCase() + ".mjs";
      console.log(`the ${harness} pstack plugin is out of date. Run \`${run}\`.`);
      process.exit(1);
    }
    console.log(`the ${harness} pstack plugin is up to date.`);
  } else {
    rmSync(dir, { recursive: true, force: true });
    for (const [path, bytes] of outputs) {
      mkdirSync(dirname(path), { recursive: true });
      writeFileSync(path, bytes, { mode: executable.has(path) ? 0o755 : 0o644 });
    }
    const skillCount = [...plugin.keys()].filter((path) => /^skills\/[^/]+\/SKILL\.md$/.test(path)).length;
    console.log(`Generated ${harness} pstack with ${skillCount} skills.`);
  }
}
