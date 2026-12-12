import assert from "node:assert/strict"
import { mkdtempSync, readFileSync, rmSync, symlinkSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

const root = fileURLToPath(new URL("../", import.meta.url))
const home = mkdtempSync(join(tmpdir(), "shared-hooks-"))
process.env.HOME = home
process.env.HC_TERMINAL_ID = "example"
delete process.env.OPENCODE_MEMORY_MODEL
symlinkSync(join(root, "agent-shared"), join(home, ".agent-shared"), "dir")
const hooks = {}
const register = async (name, fn) => {
  assert.ok(!hooks[name])
  hooks[name] = fn
}
try {
  const source = readFileSync(join(root, "opencode/plugin/shared-hooks.js"), "utf8")
    .replace('import { Plugin } from "@opencode/plugin"', 'const Plugin = { define: p => p }')
  const plugin = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"))
  await plugin.default.setup({ location: { directory: root }, session: { hook: register }, tool: { hook: register } })
  const event = {sessionID:"one", model:{providerID:"example", id:"model"}, system:[],
    messages:[{role:"user", id:"first", content:[{type:"text", text:"hello"}]}]}
  const before = JSON.stringify(event.messages)
  await hooks.context(event)
  assert.equal(JSON.stringify(event.messages), before)
  const text = event.system.map(part => part.text).join("")
  assert.match(text, /SKILL\.md/)
  assert.match(text, /herdr-context/)
  assert.doesNotMatch(text, /personal-memory/)
  assert.match(text, /個人記憶の取得は無効/)
  assert.equal(typeof hooks.compaction, "function")
  await hooks.compaction(event)
  const compacted = {...event, system:[], messages:[{role:"user", id:"checkpoint", content:[]}]}
  await hooks.context(compacted)
  assert.match(compacted.system.map(part => part.text).join(""), /compaction-recovery/)
  const next = {...compacted, system:[]}
  await hooks.context(next)
  assert.doesNotMatch(next.system.map(part => part.text).join(""), /compaction-recovery/)
  const tool = {tool:"shell", sessionID:"one", status:"completed",
    input:{command:"gh issue comment 1"}, result:{content:[],output:{output:"https://github.com/example/repo/issues/1"}}}
  await hooks["execute.after"](tool)
  assert.match(tool.result.content[0].text, /コメント本文は未取得/)
  if (process.argv.includes("--list")) console.log(JSON.stringify(Object.keys(hooks)))
} finally {
  rmSync(home, {recursive:true, force:true})
}
