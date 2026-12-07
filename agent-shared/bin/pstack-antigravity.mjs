#!/usr/bin/env node
import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { ROOT, PSTACK, SHA, frontmatter, renderPlugin, syncGenerated, text } from "./pstack-plugin.mjs";

const dir = join(ROOT, "agent-shared", "pstack-antigravity");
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

const plugin = renderPlugin("Antigravity", (files, { name, version, description }) => {
  files.set("plugin.json", text(`${JSON.stringify({ name, version, description }, null, 2)}\n`));
  for (const [path, bytes] of files) {
    if (!path.startsWith("agents/") || !path.endsWith(".md")) continue;
    const { fields, body } = frontmatter(bytes.toString("utf8"));
    // agy は Cursor のモデル名を含む agent 定義を読み飛ばす。
    files.set(path, text(`---\nname: ${fields.name}\ndescription: ${JSON.stringify(fields.description)}\nmainAgent: false\n---\n${body}`));
  }
}, adapter);
syncGenerated("Antigravity", join(dir, "plugin"), plugin, {
  exact: true,
  external: new Map([[join(dir, "antigravity.md"), text(adapter)]]),
});
