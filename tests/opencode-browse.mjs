// test-manual: 本人のブラウザーに OpenCode Browse 拡張機能を接続して確かめる
import { spawnSync } from "node:child_process"

function browse(...args) {
  const result = spawnSync("browse", args, { encoding: "utf8", timeout: 15000, windowsHide: true })
  if (result.error || result.status !== 0) {
    throw new Error(`browse ${args[0]} を実行できませんでした。`)
  }
  return result.stdout
}

try {
  const status = JSON.parse(browse("status", "--json"))
  if (status.connected !== true || status.pairingState !== "connected" || status.extension?.connected !== true) {
    throw new Error("OpenCode Browse 拡張機能が接続されていません。")
  }

  const { tabs } = JSON.parse(browse("tabs"))
  const lent = tabs.filter(tab => tab.lent === true && /brave/i.test(tab.browser))
  if (lent.length !== 1) {
    throw new Error("Brave で検証対象のタブ 1 件を貸し出してください。")
  }

  const id = lent[0].tab
  if (!Number.isSafeInteger(id) || id < 0) {
    throw new Error("貸し出し済みタブの ID を取得できませんでした。")
  }
  const snapshot = browse("snapshot", "--tab", String(id))
  if (!/^\s*-\s+(?:\w+|\[)/m.test(snapshot)) {
    throw new Error("Browse が返したスナップショットにページ要素がありません。")
  }

  console.log("PASS: OpenCode Browse 拡張機能が Brave の貸し出し済みタブ 1 件を読み取りました。")
} catch (error) {
  console.error(error instanceof SyntaxError ? "Browse の JSON 応答を読み取れませんでした。" : error.message)
  process.exitCode = 1
}
