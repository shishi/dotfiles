import { Plugin } from "@opencode/plugin"
import { execFile, execFileSync } from "node:child_process"
import { homedir } from "node:os"
import { join, resolve } from "node:path"

const shared = join(homedir(), ".agent-shared")
const bash = process.platform === "win32"
  ? resolve(execFileSync("git", ["--exec-path"], {encoding:"utf8", windowsHide:true}).trim(), "../../../bin/bash.exe")
  : "bash"

function memoryEnabled(model) {
  const models = process.env.OPENCODE_MEMORY_MODELS
  const enabled = process.env.OPENCODE_MEMORY_ENABLED?.trim().toLowerCase()
  const id = model.providerID + "/" + model.id
  // 旧設定だけで使っていた環境では、単一モデルの指定が有効化も兼ねる。
  if (models === undefined && enabled === undefined) return process.env.OPENCODE_MEMORY_MODEL === id
  if (enabled !== "enable" && enabled !== "true") return false
  if (models === undefined) return process.env.OPENCODE_MEMORY_MODEL === id
  return models.split(",").some(entry => entry.trim() === id)
}

function run(script, args, input, timeout = 10000) {
  const file = join(shared, "hooks", script)
  return new Promise((resolve, reject) => {
    const child = execFile(bash, [file, ...args], {cwd:input?.cwd, timeout, windowsHide:true}, (error, stdout) => {
      if (error) return reject(new Error(script + " failed (" + error.code + ")"))
      try {
        resolve(JSON.parse(stdout).hookSpecificOutput?.additionalContext ?? "")
      } catch {
        resolve(stdout.trim())
      }
    })
    child.stdin.on("error", error => {
      if (error.code !== "EPIPE" && error.code !== "EOF") reject(error)
    })
    child.stdin.end(JSON.stringify(input))
  })
}

export default Plugin.define({
  id: "dotfiles-shared-hooks",
  async setup(ctx) {
    const cwd = ctx.location.directory
    const sessions = new Map()
    const reminders = new Map()
    let kata, activeRoot
    const herdr = process.env.HC_TERMINAL_ID ? await run("herdr-skill-nudge.sh", []) : ""

    // 子の会話は同じサーバー内で動き、環境変数では見分けられない。親 ID は途中で変わらないので一度だけ調べる。
    const children = new Map()
    async function isChild(sessionID) {
      if (!children.has(sessionID)) children.set(sessionID, Boolean((await ctx.session.get({sessionID})).parentID))
      return children.get(sessionID)
    }

    // 圧縮の開始だけでは要約の成功は分からない。次の送信で履歴の置換を確認する。
    const compacting = new Map()
    await ctx.session.hook("compaction", event => {
      compacting.set(event.sessionID, event.messages[0]?.id)
    })

    await ctx.session.hook("experimental.idle", async ({sessionID}) => {
      if (await isChild(sessionID)) return
      const text = await run("task-monitor.sh", ["opencode", "pending"], {cwd, session_id:sessionID})
      if (text) await ctx.session.synthetic({sessionID, text})
    })

    await ctx.session.hook("context", async event => {
      const user = event.messages.findLast(message => message.role === "user")
      if (!user) return
      const input = {cwd, session_id:"opencode-" + event.sessionID}
      const add = text => { if (text) event.system.push({type:"text", text}) }
      const first = compacting.get(event.sessionID)
      compacting.delete(event.sessionID)
      if (first && event.messages[0].id !== first) {
        add(await run("compaction-recovery.sh", ["opencode"], input))
        sessions.delete(event.sessionID)
      }
      add(herdr)
      if (!await isChild(event.sessionID)) {
        if (activeRoot !== event.sessionID) {
          kata = await run("kata-entry.sh", ["opencode"], {cwd, session_id:event.sessionID})
          activeRoot = event.sessionID
        }
        add(kata)
      }
      if (reminders.get(event.sessionID)?.id !== user.id) {
        const text = await run("skill-check-note.sh", ["opencode"], {cwd, session_id:event.sessionID})
        reminders.set(event.sessionID, {id:user.id, text})
      }
      add(reminders.get(event.sessionID).text)
      add(`ブラウザーの操作や画面確認が必要になったら、操作前に opencode-browse skill を開いて従ってください。
一覧に出ない場合は、読み取りが許可されている OpenCode 設定ディレクトリの skills/opencode-browse/SKILL.md を read ツールで開いてください。設定ディレクトリは通常 ~/.config/opencode です。XDG_CONFIG_HOME があればその配下の opencode です。
PowerShell で読む場合は [Console]::OutputEncoding = [Text.Encoding]::UTF8 を設定してから Get-Content -Encoding utf8 -LiteralPath を使ってください。本文を読めない場合はブラウザー操作を止めてください。`)
      // モデル切替後も毎回確認し、個人記憶は会話履歴に書き込まない。
      if (!memoryEnabled(event.model)) {
        sessions.delete(event.sessionID)
        add("このモデルでは個人記憶の取得は無効です。記憶の検索・保存・注入漏れの復旧は行わず、手動でも取得しないでください。")
        return
      }
      let state = sessions.get(event.sessionID)
      if (!state) {
        state = {startup:run("inject-memory.sh", [], input, 20000)}
        sessions.set(event.sessionID, state)
      }
      try {
        const startup = await state.startup
        if (state.id !== user.id) {
          input.prompt = user.content.filter(p => p.type === "text").map(p => p.text).join("\n")
          state.id = user.id
          state.lookup = run("inject-memory.sh", ["lookup"], input)
        }
        const lookup = await state.lookup
        if (lookup.startsWith("<personal-memory-warning>")) sessions.delete(event.sessionID)
        else add(startup)
        add(lookup)
      } catch (error) {
        sessions.delete(event.sessionID)
        throw error
      }
    })

    await ctx.tool.hook("execute.after", async event => {
      if (event.tool !== "shell" || event.status !== "completed" || !event.input.command) return
      const text = await run("outward-write-readback.sh", [], {
        cwd:resolve(cwd, event.input.workdir || "."), tool_input:event.input, tool_response:event.result.output?.output,
      }, 30000)
      if (text) event.result.content.push({type:"text", text})
    })
  },
})
