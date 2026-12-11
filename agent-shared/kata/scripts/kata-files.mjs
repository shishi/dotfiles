// kata 生成物の共通部品: profiles/policies/tools/hooks と実行ビット・fixture の収集。
// Claude Code / Codex / Antigravity / OpenCode の各生成器から共用する。
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { PSTACK, isStatechartFixture, text } from "../../bin/pstack-plugin.mjs";
import { renamePath } from "./kata-transform.mjs";
import { matchComponent } from "./sync.mjs";

export const KATA = join(dirname(fileURLToPath(import.meta.url)), "..");

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    if (name === ".DS_Store" || name === "node_modules") return [];
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

export function createKataContext() {
  const profiles = JSON.parse(readFileSync(join(KATA, "profiles.json"), "utf8"));
  const upstream = JSON.parse(readFileSync(join(KATA, "upstream.json"), "utf8"));
  const inventory = JSON.parse(readFileSync(join(KATA, "inventory.json"), "utf8"));
  const includeUpstream = (path) => !["exclude", "replace"].includes(matchComponent(path, inventory)?.strategy);
  const kataVersion = upstream.kataVersion;
  const description = `kata: rigorous agent workflows you can parallelize with confidence. Derived from the upstream plugin at commit ${upstream.commit} (version ${upstream.version}; see policies/upstream.json).`;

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
  return {
    profiles,
    upstream,
    inventory,
    kataVersion,
    description,
    fixtures,
    executable,
    includeUpstream,
    renderOptions: { includeUpstream: (path) => !isStatechartFixture(path) && includeUpstream(path) },
  };
}

export function addKataFiles(files, harness, ctx) {
  for (const [path, bytes] of ctx.fixtures) files.set(path, bytes);
  files.set("README.md", text(`# kata\n\n${ctx.description}\n\n- [Set up and run a task](docs/guide/01-setup.md)\n- [Choose the kata playbook](docs/guide/02-kata-mode.md)\n`));
  files.set("policies/models.json", text(`${JSON.stringify({
    context: ctx.profiles.context,
    models: ctx.profiles.models,
    measurement: ctx.profiles.measurement,
  }, null, 2)}\n`));
  files.set("policies/principles.json", text(`${JSON.stringify(ctx.profiles.principles, null, 2)}\n`));
  files.set("policies/upstream.json", text(`${JSON.stringify(ctx.upstream, null, 2)}\n`));
  for (const tool of ["kata-record.py", "kata-usage.py"]) {
    files.set(`tools/${tool}`, text(readFileSync(join(KATA, "scripts", tool), "utf8")));
  }
  if (harness === "claude" || harness === "codex") {
    const rootVariable = harness === "claude" ? "CLAUDE_PLUGIN_ROOT" : "PLUGIN_ROOT";
    const events = ["Stop", "SubagentStart", "SubagentStop"];
    const handlers = [{ hooks: [{ type: "command", command: `python3 "\${${rootVariable}}/tools/kata-record.py" --hook ${harness}` }] }];
    files.set("hooks/hooks.json", text(`${JSON.stringify({ hooks: Object.fromEntries(events.map((event) => [event, handlers])) }, null, 2)}\n`));
  }
  return files;
}

export function kataManifest(manifest, ctx) {
  return {
    name: "kata",
    version: ctx.kataVersion,
    description: manifest.description ? `kata: ${manifest.description.replace(/^pstack[^:]*:\s*/, "")} Derived from the upstream plugin at commit ${ctx.upstream.commit} (version ${ctx.upstream.version}; see policies/upstream.json).` : ctx.description,
    author: manifest.author,
    homepage: manifest.homepage,
    repository: manifest.repository,
    license: manifest.license,
    keywords: [...new Set([...(manifest.keywords ?? []).filter((k) => k !== "pstack"), "kata"])],
  };
}
