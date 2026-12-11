#!/usr/bin/env node
// kata の Claude Code 版と Codex 版を生成する。
// 上流 pstack の生成規則 (agent-shared/bin/pstack-plugin.mjs) で両プラグインの骨格を作り、
// kata-transform.mjs の共通変換を適用してから policies/ と tools/ を添える。
import { existsSync, readFileSync, readdirSync, realpathSync, statSync } from "node:fs";
import { basename, dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { PSTACK, frontmatter, isStatechartFixture, renderPlugin, syncGenerated, text } from "../../bin/pstack-plugin.mjs";
import { applyCommonTransform, renamePath } from "./kata-transform.mjs";
import { matchComponent } from "./sync.mjs";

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

const profiles = JSON.parse(readFileSync(join(KATA, "profiles.json"), "utf8"));
const upstream = JSON.parse(readFileSync(join(KATA, "upstream.json"), "utf8"));
const inventory = JSON.parse(readFileSync(join(KATA, "inventory.json"), "utf8"));
const includeUpstream = (path) => !["exclude", "replace"].includes(matchComponent(path, inventory)?.strategy);
const renderOptions = { includeUpstream: (path) => !isStatechartFixture(path) && includeUpstream(path) };
const workflow = readFileSync(join(KATA, "adapters", "workflow.md"));
const kataVersion = upstream.kataVersion;
const description = `kata: rigorous agent workflows you can parallelize with confidence. Derived from the upstream plugin at commit ${upstream.commit} (version ${upstream.version}; see policies/upstream.json).`;

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    if (name === ".DS_Store" || name === "node_modules") return [];
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

// 名前変更で上流パスから外れるファイルも実行ビットを保つ。
const executable = new Set();
const fixtures = new Map();
for (const root of ["skills", "agents", "docs/guide"]) {
  for (const path of walk(join(PSTACK, root))) {
    const upstreamPath = relative(PSTACK, path).split("\\").join("/");
    if (!includeUpstream(upstreamPath)) continue;
    if (isStatechartFixture(upstreamPath)) fixtures.set(upstreamPath, readFileSync(path));
    if (statSync(path).mode & 0o111) executable.add(renamePath(upstreamPath));
  }
}

function addKataFiles(files, harness) {
  for (const [path, bytes] of fixtures) files.set(path, bytes);
  files.set("README.md", text(`# kata\n\n${description}\n\n- [Set up and run a task](docs/guide/01-setup.md)\n- [Choose the kata playbook](docs/guide/02-kata-mode.md)\n`));
  files.set("policies/models.json", text(`${JSON.stringify({
    context: profiles.context,
    models: profiles.models,
    measurement: profiles.measurement,
  }, null, 2)}\n`));
  files.set("policies/principles.json", text(`${JSON.stringify(profiles.principles, null, 2)}\n`));
  files.set("policies/upstream.json", text(`${JSON.stringify(upstream, null, 2)}\n`));
  for (const tool of ["kata-record.py", "kata-usage.py"]) {
    files.set(`tools/${tool}`, text(readFileSync(join(KATA, "scripts", tool), "utf8")));
  }
  const rootVariable = harness === "claude" ? "CLAUDE_PLUGIN_ROOT" : "PLUGIN_ROOT";
  const events = ["Stop", "SubagentStart", "SubagentStop"];
  const handlers = [{ hooks: [{ type: "command", command: `python3 "\${${rootVariable}}/tools/kata-record.py" --hook ${harness}` }] }];
  files.set("hooks/hooks.json", text(`${JSON.stringify({ hooks: Object.fromEntries(events.map((event) => [event, handlers])) }, null, 2)}\n`));
  return files;
}

function kataManifest(manifest) {
  return {
    name: "kata",
    version: kataVersion,
    description: manifest.description ? `kata: ${manifest.description.replace(/^pstack[^:]*:\s*/, "")} Derived from the upstream plugin at commit ${upstream.commit} (version ${upstream.version}; see policies/upstream.json).` : description,
    author: manifest.author,
    homepage: manifest.homepage,
    repository: manifest.repository,
    license: manifest.license,
    keywords: [...new Set([...(manifest.keywords ?? []).filter((k) => k !== "pstack"), "kata"])],
  };
}

// Claude Code 版
const claudeAdapter = readFileSync(join(KATA, "adapters", "claude.md"), "utf8");
const claudePlugin = applyCommonTransform(renderPlugin("Claude Code", (files, manifest) => {
  files.set("docs/harness/workflow.md", workflow);
  const m = kataManifest(manifest);
  files.set("plugin.json", text(`${JSON.stringify(m, null, 2)}\n`));
  files.set(".claude-plugin/plugin.json", text(`${JSON.stringify(m, null, 2)}\n`));
  // dist/claude 自体をローカル marketplace にできる形にする (plugin はルートにある)。
  files.set(".claude-plugin/marketplace.json", text(`${JSON.stringify({
    name: "kata-local",
    owner: { name: "kata" },
    plugins: [{ name: "kata", source: "./", description: m.description }],
  }, null, 2)}\n`));
}, claudeAdapter, renderOptions));
addKataFiles(claudePlugin, "claude");
// 書き込みは両プラグインのレンダーと変換が済んでからまとめて行う (片方だけ新しくなる混在を避ける)。

// Codex 版
const codexAdapter = readFileSync(join(KATA, "adapters", "codex.md"), "utf8");
const codexPlugin = applyCommonTransform(renderPlugin("Codex", (files, manifest, classes) => {
  files.set("docs/harness/workflow.md", workflow);
  for (const [skill, { manualOnly }] of classes) {
    if (manualOnly) {
      files.set(`skills/${skill}/agents/openai.yaml`, text(`policy:\n  allow_implicit_invocation: false\n`));
    }
  }
  const m = kataManifest(manifest);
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
}, codexAdapter, renderOptions));
addKataFiles(codexPlugin, "codex");

function tomlString(value) {
  return `"${value.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
}

const GENERATED = `Generated by ${COMMAND} from agent-shared/pstack. Do not edit.`;
const codexAgents = new Map();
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
  codexAgents.set(agentOut, text(
    `# ${GENERATED}\n# Source: agent-shared/kata/dist/codex/plugins/kata/${path}\n` +
    `name = ${tomlString(fields.name)}\n` +
    `description = ${tomlString(fields.description)}\n` +
    `developer_instructions = '''\n${body.replace(/^\n+/, "")}'''\n`,
  ));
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
