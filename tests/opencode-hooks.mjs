import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import { cpSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs"
import { homedir, tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

const root = fileURLToPath(new URL("../", import.meta.url))
const home = mkdtempSync(join(tmpdir(), "shared-hooks-"))
process.env.HOME = home
process.env.USERPROFILE = home
process.env.XDG_STATE_HOME = join(home, "state")
process.env.XDG_CACHE_HOME = join(home, "cache")
process.env.XDG_DATA_HOME = join(home, "data")
for (const key of Object.keys(process.env)) {
  if (key.startsWith("GIT_")) delete process.env[key]
}
process.env.GIT_ALLOW_PROTOCOL = "file"
process.env.HC_TERMINAL_ID = "example"
delete process.env.OPENCODE_MEMORY_MODEL
delete process.env.OPENCODE_MEMORY_MODELS
delete process.env.OPENCODE_MEMORY_ENABLED
// 委譲された子がこの試験を実行しても、親の会話の条件で確かめる。
delete process.env.AGENT_DELEGATED_SESSION
delete process.env.T3CODE_THREAD_ID
const hooks = {}
const register = async (name, fn) => {
  assert.ok(!hooks[name])
  hooks[name] = fn
}
try {
  assert.equal(homedir(), home)
  const shared = join(home, ".agent-shared")
  const memory = join(home, ".local/state/agent-memory/personal.sqlite3")
  mkdirSync(shared, {recursive:true})
  cpSync(join(root, "agent-shared/hooks"), join(shared, "hooks"), {recursive:true})
  cpSync(join(root, "agent-shared/kata/dist/opencode/skills/kata-mode/SKILL.md"), join(shared, "kata/dist/opencode/skills/kata-mode/SKILL.md"))
  const recorder = join(shared, "kata/scripts/kata-record.py")
  cpSync(join(root, "agent-shared/kata/scripts/kata-record.py"), recorder)
  process.env.KATA_EVENTS = join(home, "events.jsonl")
  const memoryCLI = join(root, "agent-shared/bin/memory-sqlite")
  const { revision } = JSON.parse(execFileSync("python3", [memoryCLI, "init"]))
  const changes = {
    "CORE.md": "# Core\nAZALEA_814\n",
    "MEMORY.md": "# Index\n- [saffron](cove.md) — saffron\n- [rhodonite](rise.md) — rhodonite\n",
    "cove.md": "# saffron\nLAMP_319\n",
    "rise.md": "# rhodonite\nTREE_623\n",
  }
  const patch = join(home, "patch.json")
  writeFileSync(patch, JSON.stringify({base:revision, changes}))
  execFileSync("python3", [memoryCLI, "patch", revision, patch, "Add fixtures", ...Object.keys(changes)])
  let source = readFileSync(join(root, "opencode/plugin/shared-hooks.js"), "utf8")
    .replace('import { Plugin } from "@opencode/plugin"', 'const Plugin = { define: p => p }')
  if (process.platform === "win32") {
    // 試験用ホームには Scoop がないため、試験を実行する Git に付属の Bash を使う。
    const bash = join(execFileSync("git", ["--exec-path"]).toString().trim(), "../../../bin/bash.exe")
    source = source.replace('join(homedir(), "scoop/apps/git/current/bin/bash.exe")', JSON.stringify(bash))
  }
  const nudge = join(shared, "hooks/herdr-skill-nudge.sh")
  writeFileSync(nudge, 'test -z "$(cat)" || exit 1\n' + readFileSync(nudge, "utf8"))
  const plugin = await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"))
  const continuations = []
  await plugin.default.setup({ location: { directory: root }, session: { hook: register, synthetic: async input => continuations.push(input), get: async ({sessionID}) => ({id:sessionID, parentID: sessionID === "child" ? "one" : undefined}) }, tool: { hook: register } })
  const event = {sessionID:"one", model:{providerID:"example", id:"model"}, system:[],
    messages:[{role:"user", id:"first", content:[{type:"text", text:"Brave で開いているページを確認して"}]}]}
  const before = JSON.stringify(event.messages)
  await hooks.context(event)
  assert.equal(JSON.stringify(event.messages), before)
  const text = event.system.map(part => part.text).join("")
  assert.match(text, /\bopencode-browse\b/, "ブラウザーの依頼では OpenCode 専用 skill を案内する")
  assert.match(text, /SKILL\.md/)
  assert.match(text, /herdr-context/)
  assert.match(text, /<kata-mode part="all">[^]+<\/kata-mode>/, "親の会話に kata の入口を渡す")
  const child = {...event, sessionID:"child", system:[]}
  await hooks.context(child)
  assert.doesNotMatch(child.system.map(part => part.text).join(""), /<kata-mode/, "委譲された子には渡さない")
  const record = (sessionID, update) => execFileSync("python3", [recorder], {
    env: {...process.env, OPENCODE_SESSION_ID:sessionID},
    input:JSON.stringify({harness:"opencode", run_id:sessionID, ...update}),
  })
  for (const sessionID of ["one", "child"]) record(sessionID, {status:"running", required_checks:["verify"]})
  const idle = sessionID => hooks["experimental.idle"]({sessionID, background:[]})
  await idle("child")
  await idle("unrelated")
  await idle("one")
  assert.equal(continuations.length, 1)
  assert.equal(continuations[0].sessionID, "one")
  assert.match(continuations[0].text, /verify/)
  const proof = join(home, "evidence")
  writeFileSync(proof, "ok")
  mkdirSync(join(home, "data/opencode"), {recursive:true})
  execFileSync("python3", ["-c", `
import json, sqlite3, sys, time
with sqlite3.connect(sys.argv[1]) as db:
    db.execute('CREATE TABLE session_part (session_id, message_id, call_id, type, data)')
    row = {'name':'shell', 'time':{'ran':time.time()*1000}, 'state':{'status':'completed',
           'metadata':{'exit':0}, 'input':{'command':'test'}, 'content':[{'type':'text','text':'ok'}]}}
    db.execute("INSERT INTO session_part VALUES ('one', 'msg', 'tool', 'tool', ?)", (json.dumps(row),))
`, join(home, "data/opencode/opencode.db")])
  record("one", {status:"done", acceptance:"pass", tests:{status:"pass"},
    checks:{verify:{status:"pass", message_id:"msg", call_id:"tool", targets:[proof]}}})
  await idle("one")
  assert.equal(continuations.length, 1)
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

  process.env.OPENCODE_MEMORY_MODEL = "example/model"
  async function send(id, prompt, model = event.model, sessionID = event.sessionID) {
    const messages = [{role:"user", id, content:[{type:"text", text:prompt}]}]
    const original = structuredClone(messages)
    const system = []
    await hooks.context({...event, sessionID, model, messages, system})
    assert.deepEqual(messages, original)
    return system.map(part => part.text).join("\n")
  }
  const first = await send("a", "saffron")
  assert.equal(first.match(/AZALEA_814/g)?.length, 1)
  assert.match(first, /語句検索の候補: cove\.md/)
  assert.equal(await send("a", "saffron"), first)
  assert.match(await send("b", "rhodonite"), /語句検索の候補: rise\.md/)
  for (const model of [{providerID:"other", id:"model"}, {providerID:"example", id:"other"}]) {
    const disabled = await send("b", "rhodonite", model)
    assert.doesNotMatch(disabled, /AZALEA_814|記憶検索|rise\.md/)
    assert.match(disabled, /手動でも取得しない/)
    assert.match(await send("b", "rhodonite"), /AZALEA_814/)
  }
  renameSync(memory, join(home, "saved"))
  const unavailable = await send("c", "saffron")
  assert.match(unavailable, /personal-memory-warning/)
  assert.doesNotMatch(unavailable, /AZALEA_814|cove\.md/)
  renameSync(join(home, "saved"), memory)
  assert.match(await send("c", "saffron"), /語句検索の候補: cove\.md/)

  async function checkDisabled(model) {
    const output = await send("d", "saffron", model)
    assert.doesNotMatch(output, /AZALEA_814|記憶検索|cove\.md/)
    assert.match(output, /個人記憶の取得は無効/)
  }
  process.env.OPENCODE_MEMORY_ENABLED = "Disable"
  await checkDisabled(event.model)
  delete process.env.OPENCODE_MEMORY_ENABLED
  process.env.OPENCODE_MEMORY_MODELS = " example/model, other/team/model , example/model "
  await checkDisabled(event.model)
  const second = {providerID:"other", id:"team/model"}
  process.env.OPENCODE_MEMORY_ENABLED = "Enable"
  for (const model of [event.model, second]) {
    const output = await send("d", "saffron", model)
    assert.equal(output.match(/AZALEA_814/g)?.length, 1)
    assert.match(output, /語句検索の候補: cove\.md/)
  }
  const state = join(home, ".local/state/agent-memory")
  renameSync(state, join(home, "uninitialized"))
  const large = "a".repeat(4 * 1024 * 1024)
  assert.doesNotMatch(await send("empty", large, event.model, "new"), /AZALEA_814|記憶検索/)
  const inject = join(shared, "hooks/inject-memory.sh")
  const original = readFileSync(inject)
  writeFileSync(inject, "exit 23\n")
  await assert.rejects(send("failed", large, event.model, "new"), /inject-memory\.sh failed \(23\)/)
  writeFileSync(inject, original)
  renameSync(join(home, "uninitialized"), state)
  await checkDisabled({providerID:"other", id:"model"})
  await checkDisabled({providerID:"example", id:"model-v2"})
  for (const value of ["Disable", "false", "", "typo"]) {
    process.env.OPENCODE_MEMORY_ENABLED = value
    await checkDisabled(second)
  }
  process.env.OPENCODE_MEMORY_ENABLED = "true"
  assert.match(await send("d", "saffron", second), /AZALEA_814/)
  process.env.OPENCODE_MEMORY_MODELS = ""
  await checkDisabled(event.model)
  delete process.env.OPENCODE_MEMORY_MODEL
  delete process.env.OPENCODE_MEMORY_MODELS
  await checkDisabled(event.model)
  if (process.argv.includes("--list")) console.log(JSON.stringify(Object.keys(hooks)))
} finally {
  rmSync(home, {recursive:true, force:true})
}
