#!/usr/bin/env node
import { existsSync, lstatSync, readdirSync, readFileSync, realpathSync, statSync, unlinkSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { PSTACK, SHA, frontmatter, renderPlugin, syncGenerated, text } from "../../bin/pstack-plugin.mjs";
import { applyCommonTransform } from "./kata-transform.mjs";
import { addKataFiles, createKataContext, kataManifest } from "./kata-files.mjs";

const KATA = join(dirname(fileURLToPath(import.meta.url)), "..");
const COMMAND = "node agent-shared/kata/scripts/build.mjs";
const distArg = process.argv.indexOf("--dist-root");
if (distArg >= 0 && !process.argv[distArg + 1]) {
  console.log("FAIL --dist-root requires a directory argument");
  process.exit(1);
}
const DIST = distArg >= 0 ? resolve(process.argv[distArg + 1]) : join(KATA, "dist");
{
  const canon = (p) => (existsSync(p) ? realpathSync(p) : resolve(p));
  const repoRoot = canon(resolve(KATA, "..", ".."));
  const home = process.env.HOME ? canon(process.env.HOME) : null;
  if (canon(DIST) === "/" || canon(DIST) === repoRoot || (home && canon(DIST) === home)) {
    console.log(`FAIL refusing to use unsafe --dist-root: ${DIST}`);
    process.exit(1);
  }
}

const ctx = createKataContext();
const { fixtures, executable } = ctx;
const workflow = readFileSync(join(KATA, "adapters", "workflow.md"));

function renderKata(harness, configure, adapter) {
  return applyCommonTransform(renderPlugin(harness, (files, manifest, classes) => {
    files.set("docs/harness/workflow.md", workflow);
    configure(files, manifest, classes);
  }, adapter, ctx.renderOptions));
}

// Claude Code 版
const claudeAdapter = readFileSync(join(KATA, "adapters", "claude.md"), "utf8");
const claudePlugin = renderKata("Claude Code", (files, manifest) => {
  const m = kataManifest(manifest, ctx);
  files.set("plugin.json", text(`${JSON.stringify(m, null, 2)}\n`));
  files.set(".claude-plugin/plugin.json", text(`${JSON.stringify(m, null, 2)}\n`));
  // dist/claude 自体をローカル marketplace にできる形にする (plugin はルートにある)。
  files.set(".claude-plugin/marketplace.json", text(`${JSON.stringify({
    name: "kata-local",
    owner: { name: "kata" },
    plugins: [{ name: "kata", source: "./", description: m.description }],
  }, null, 2)}\n`));
}, claudeAdapter);
addKataFiles(claudePlugin, "claude", ctx);

// Codex 版
const codexAdapter = readFileSync(join(KATA, "adapters", "codex.md"), "utf8");
const codexPlugin = renderKata("Codex", (files, manifest, classes) => {
  for (const [skill, { manualOnly }] of classes) {
    if (manualOnly) {
      files.set(`skills/${skill}/agents/openai.yaml`, text(`policy:\n  allow_implicit_invocation: false\n`));
    }
  }
  const m = kataManifest(manifest, ctx);
  files.set(".codex-plugin/plugin.json", text(`${JSON.stringify({
    ...m,
    skills: "./skills/",
    interface: {
      displayName: "kata",
      shortDescription: m.description,
      developerName: manifest.author?.name,
      category: "Coding",
    },
  }, null, 2)}\n`));
}, codexAdapter);
addKataFiles(codexPlugin, "codex", ctx);

// Antigravity 版
function buildAntigravityAdapter() {
  const { title, intro, upstream, sections } = JSON.parse(readFileSync(join(KATA, "adapters", "antigravity.json"), "utf8"));
  if (!statSync(join(PSTACK, upstream.path)).isFile()) throw new Error(upstream.path);
  const link = `[${upstream.label}](https://github.com/cursor/plugins/blob/${SHA}/pstack/${upstream.path})`;
  const blocks = [`# ${title}`, intro.replace("{upstream}", link)];
  for (const { heading, paragraphs = [], columns, rows } of sections) {
    blocks.push(`## ${heading}`, ...paragraphs);
    if (columns) {
      const row = (cells) => `| ${cells.join(" | ")} |`;
      blocks.push([row(columns), "|---|---|", ...rows.map(row)].join("\n"));
    }
  }
  return blocks.join("\n\n") + "\n";
}
const antigravityAdapter = buildAntigravityAdapter();
const antigravityPlugin = renderKata("Antigravity", (files, manifest) => {
  const m = kataManifest(manifest, ctx);
  files.set("plugin.json", text(`${JSON.stringify({ name: m.name, version: m.version, description: m.description }, null, 2)}\n`));
}, antigravityAdapter);
// agy は Cursor のモデル名を含む agent 定義を読み飛ばすため、変換後の定義を Antigravity 形式へ寄せる。
for (const [path, bytes] of antigravityPlugin) {
  if (!path.startsWith("agents/") || !path.endsWith(".md")) continue;
  const { fields, body } = frontmatter(bytes.toString("utf8"));
  antigravityPlugin.set(path, text(`---\nname: ${fields.name}\ndescription: ${JSON.stringify(fields.description)}\nmainAgent: false\n---\n${body}`));
}
for (const name of ["spec-scope-reviewer", "correctness-reviewer"]) {
  const src = readFileSync(join(KATA, "..", "..", "claude", "agents", `${name}.md`), "utf8");
  const { fields, body } = frontmatter(src);
  antigravityPlugin.set(`agents/${name}.md`, text(`---\nname: ${name}\ndescription: ${JSON.stringify(fields.description)}\nmainAgent: false\n---\n${body}`));
}
addKataFiles(antigravityPlugin, "antigravity", ctx);

// OpenCode 版
const opencodeAdapter = readFileSync(join(KATA, "adapters", "opencode.md"), "utf8");
const opencodePlugin = renderKata("OpenCode", (files, manifest) => {
  const m = kataManifest(manifest, ctx);
  files.set("plugin.json", text(`${JSON.stringify({ name: m.name, version: m.version, description: m.description }, null, 2)}\n`));
}, opencodeAdapter);
for (const [path, bytes] of [...opencodePlugin]) {
  if (!path.endsWith(".md")) continue;
  const markdown = bytes.toString("utf8").replace(/(\]\((?:\.\.\/)+)agents\//g, "$1agent/");
  if (!path.startsWith("agents/")) {
    opencodePlugin.set(path, text(markdown));
    continue;
  }
  const { fields, body } = frontmatter(markdown);
  opencodePlugin.delete(path);
  const desc = fields.description ?? "";
  const yamlDesc = /[:#]\s|^[>|*'"]/.test(desc) ? JSON.stringify(desc) : desc;
  opencodePlugin.set(path.replace("agents/", "agent/"), text(`---\ndescription: ${yamlDesc}\nmode: subagent\n---\n${body}`));
}
addKataFiles(opencodePlugin, "opencode", ctx);

function tomlString(value) {
  return `"${value.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
}

const GENERATED = `Generated by ${COMMAND} from agent-shared/pstack. Do not edit.`;
const codexAgents = new Map();
const installed = join(KATA, "..", "..", "codex", "agents");
const retired = [];
for (const [path, bytes] of codexPlugin) {
  if (!path.startsWith("agents/") || !path.endsWith(".md")) continue;
  const { fields, body } = frontmatter(bytes.toString("utf8"));
  const stem = basename(path, ".md");
  if (!/^[a-z0-9][a-z0-9-]*$/.test(fields.name ?? "") || fields.name !== stem) {
    console.log(`FAIL ${path} agent name ${JSON.stringify(fields.name)} does not match its file name`);
    process.exit(1);
  }
  if (body.includes("'''")) {
    console.log(`FAIL ${path} body contains ''' and cannot be a TOML literal string`);
    process.exit(1);
  }
  const agentOut = join(DIST, "codex", "agents", `${fields.name}.toml`);
  if (codexAgents.has(agentOut)) {
    console.log(`FAIL duplicate Codex agent name: ${fields.name}`);
    process.exit(1);
  }
  const definition = text(
    `# ${GENERATED}\n# Source: agent-shared/kata/dist/codex/plugins/kata/${path}\n` +
    `name = ${tomlString(fields.name)}\n` +
    `description = ${tomlString(fields.description)}\n` +
    `developer_instructions = '''\n${body.replace(/^\n+/, "")}'''\n`,
  );
  codexAgents.set(agentOut, definition);
  if (distArg < 0 && ctx.profiles.deployCodexAgents) {
    const target = join(installed, basename(agentOut));
    const info = lstatSync(target, { throwIfNoEntry: false });
    if (info && (!info.isFile() || !readFileSync(target, "utf8").startsWith(`# ${GENERATED}\n`))) {
      throw new Error(`Refusing to replace an unmanaged role: ${target}`);
    }
    codexAgents.set(target, definition);
  }
}

if (distArg < 0 && ctx.profiles.deployCodexAgents && existsSync(installed)) {
  for (const role of readdirSync(installed, { withFileTypes: true })) {
    const path = join(installed, role.name);
    if (!role.isFile() || !role.name.endsWith(".toml") || codexAgents.has(path)) continue;
    const former = join(DIST, "codex", "agents", role.name);
    const contents = readFileSync(path);
    if (!contents.toString().startsWith(`# ${GENERATED}\n`)) continue;
    if (process.argv.includes("--check") || !existsSync(former) || !contents.equals(readFileSync(former))) {
      throw new Error(`Check retired Codex role: ${role.name}`);
    }
    retired.push(path);
  }
}

const marketplace = {
  name: "kata-codex",
  interface: { displayName: "kata (Codex)" },
  plugins: [
    {
      name: "kata",
      source: { source: "local", path: "./plugins/kata" },
      policy: { installation: "AVAILABLE", authentication: "ON_INSTALL" },
      category: "Coding",
    },
  ],
};
const support = new Map([[".agents/plugins/marketplace.json", text(`${JSON.stringify(marketplace, null, 2)}\n`)]]);
syncGenerated("Kata Claude", join(DIST, "claude"), claudePlugin, { command: COMMAND, executable });
syncGenerated("Kata Codex", join(DIST, "codex"), codexPlugin, {
  prefix: "plugins/kata",
  support,
  external: codexAgents,
  command: COMMAND,
  executable,
});
syncGenerated("Kata OpenCode", join(DIST, "opencode"), opencodePlugin, { command: COMMAND, executable });
syncGenerated("Kata Antigravity", join(DIST, "antigravity"), antigravityPlugin, {
  exact: true,
  command: COMMAND,
  executable,
  external: new Map([[join(DIST, "antigravity.md"), text(antigravityAdapter)]]),
});
for (const path of retired) unlinkSync(path);
