import { Plugin } from "@opencode/plugin"
import { existsSync, readdirSync, readFileSync, realpathSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

// 引数はテンプレート展開を避け、文字列のまま prompt へ渡す。
const BUILTINS = new Set(["init", "review", "goal", "automation", "undo", "redo", "compact"])

const DEFAULT_ARGUMENTS = {
  "review-gate": "Review the current changes if no scope is specified.",
}

function skillRoots() {
  const pluginDir = dirname(fileURLToPath(import.meta.url))
  const repoRoot = join(pluginDir, "..", "..")
  const repoSkills = join(repoRoot, "opencode", "skills")
  const configHome = process.env.XDG_CONFIG_HOME || join(homedir(), ".config")
  const userSkills = join(configHome, "opencode", "skills")
  const candidates = [
    join(repoRoot, "agent-shared", "skills"),
    repoSkills,
    join(repoSkills, "kata"),
    join(homedir(), ".agent-shared", "skills"),
    userSkills,
    join(userSkills, "kata"),
  ]
  const seen = new Set()
  const roots = []
  for (const candidate of candidates) {
    if (!existsSync(candidate)) continue
    let resolved = candidate
    try {
      resolved = realpathSync(candidate)
    } catch {
      continue
    }
    if (seen.has(resolved)) continue
    seen.add(resolved)
    roots.push(candidate)
  }
  return roots
}

function frontmatter(text) {
  const match = text.match(/^---\r?\n([\s\S]*?)\r?\n---/)
  if (!match) return {}
  const fields = {}
  let key = null
  for (const line of match[1].split(/\r?\n/)) {
    const kv = line.match(/^([A-Za-z0-9_-]+):\s?(.*)$/)
    if (kv) {
      key = kv[1]
      fields[key] = kv[2].trim()
    } else if (key && /^\s+\S/.test(line)) {
      fields[key] = `${fields[key]} ${line.trim()}`.trim()
    }
  }
  for (const name of Object.keys(fields)) {
    const value = fields[name]
    if (/^(["'])(.*)\1$/.test(value)) fields[name] = value.slice(1, -1)
    if (["|", ">", "|-", ">-"].includes(value)) fields[name] = ""
  }
  return fields
}

function discoverSkills() {
  const found = new Map()
  for (const root of skillRoots()) {
    let entries
    try {
      entries = readdirSync(root, { withFileTypes: true })
    } catch {
      continue
    }
    entries.sort((a, b) => a.name.localeCompare(b.name))
    for (const entry of entries) {
      if (entry.name.startsWith(".")) continue
      if (!entry.isDirectory() && !entry.isSymbolicLink()) continue
      if (found.has(entry.name) || BUILTINS.has(entry.name)) continue
      const skillFile = join(root, entry.name, "SKILL.md")
      if (!existsSync(skillFile)) continue
      let fields
      try {
        fields = frontmatter(readFileSync(skillFile, "utf8"))
      } catch {
        continue
      }
      if (fields["user-invocable"] === "false") continue
      const description = (fields.description || "").replace(/\s+/g, " ").slice(0, 160)
      found.set(entry.name, description || `Load the ${entry.name} skill`)
    }
  }
  return found
}

export default Plugin.define({
  id: "dotfiles-shared-skills",
  async setup(ctx) {
    let skills
    try {
      skills = discoverSkills()
    } catch (error) {
      console.warn(`dotfiles-shared-skills: ${error}`)
      return
    }
    await ctx.command.transform((editor) => {
      for (const [name, description] of skills) {
        editor.add({
          name,
          description,
          async execute({ sessionID, prompt, delivery }) {
            const request = `Load the ${name} skill and follow it in this session.`
            const fallback = DEFAULT_ARGUMENTS[name]
            const head = fallback ? `${request} ${fallback}` : request
            const text = prompt.text ? `${head}\n\n${prompt.text}` : head
            await ctx.session.prompt({
              ...prompt,
              sessionID,
              text,
              delivery,
            })
          },
        })
      }
    })
  },
})
