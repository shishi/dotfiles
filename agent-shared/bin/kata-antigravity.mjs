#!/usr/bin/env node
// kata の Antigravity 版を生成する。上流 pstack から kata 共通変換を適用し、
// agent 定義を Antigravity の形式へ寄せる。
import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { ROOT, PSTACK, SHA, frontmatter, renderPlugin, syncGenerated, text } from "./pstack-plugin.mjs";
import { applyCommonTransform } from "../kata/scripts/kata-transform.mjs";
import { addKataFiles, createKataContext, kataManifest } from "../kata/scripts/kata-files.mjs";

const dir = join(ROOT, "agent-shared", "kata-antigravity");
const ctx = createKataContext();
const { title, intro, upstream, sections } = JSON.parse(readFileSync(join(dir, "adapter.json"), "utf8"));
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
const adapter = blocks.join("\n\n") + "\n";
const workflow = readFileSync(join(ROOT, "agent-shared", "kata", "adapters", "workflow.md"), "utf8");

const plugin = applyCommonTransform(renderPlugin("Antigravity", (files, manifest) => {
  files.set("docs/harness/workflow.md", workflow);
  const m = kataManifest(manifest, ctx);
  files.set("plugin.json", text(`${JSON.stringify({ name: m.name, version: m.version, description: m.description }, null, 2)}\n`));
}, adapter, ctx.renderOptions));

// agy は Cursor のモデル名を含む agent 定義を読み飛ばすため、変換後の定義を Antigravity 形式へ寄せる。
for (const [path, bytes] of plugin) {
  if (!path.startsWith("agents/") || !path.endsWith(".md")) continue;
  const { fields, body } = frontmatter(bytes.toString("utf8"));
  plugin.set(path, text(`---\nname: ${fields.name}\ndescription: ${JSON.stringify(fields.description)}\nmainAgent: false\n---\n${body}`));
}
addKataFiles(plugin, "antigravity", ctx);
syncGenerated("Kata Antigravity", join(dir, "plugin"), plugin, {
  exact: true,
  command: "node agent-shared/bin/kata-antigravity.mjs",
  executable: ctx.executable,
  external: new Map([[join(dir, "antigravity.md"), text(adapter)]]),
});
