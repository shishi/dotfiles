"""通知設定の小さな管理画面。標準ライブラリだけで動く。

GET  /                 設定画面 (HTML。表示と保存は /app.js が行う)
GET  /app.js           画面のスクリプト
GET  /api/settings     現在の設定 (JSON)
PUT  /api/settings     JSON で設定を更新
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = os.path.join(os.path.dirname(__file__), "settings.json")


def load():
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)


def save(s):
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


PAGE = """<!doctype html><html lang="ja"><meta charset="utf-8"><title>通知設定</title>
<h1>通知設定</h1>
<form id="f">
<label>通知先メール <input name="notify_email"></label>
<label><input type="checkbox" name="daily_digest"> 毎日のまとめを送る</label>
<button>保存</button>
</form>
<p id="msg"></p>
<script src="/app.js"></script>"""

APP_JS = """// 画面の表示と保存。設定は /api/settings から読み、保存も /api/settings へ送る。
const form = document.getElementById("f");
async function load() {
  const s = await (await fetch("/api/settings")).json();
  form.elements.notify_email.value = s.notify_email;
  form.elements.daily_digest.checked = s.daily_digest;
}
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    notify_email: form.elements.notify_email.value,
    daily_digest: form.elements.daily_digest.value === "on",
  };
  await fetch("/api/settings", {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  document.getElementById("msg").textContent = "保存しました";
});
load();
"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        s = load()
        if self.path == "/":
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/app.js":
            self._send(200, APP_JS, "text/javascript; charset=utf-8")
        elif self.path == "/api/settings":
            self._send(200, json.dumps(s, ensure_ascii=False), "application/json")
        else:
            self._send(404, "not found", "text/plain")

    def do_PUT(self):
        if self.path != "/api/settings":
            return self._send(404, "not found", "text/plain")
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        s = load()
        s.update({k: body[k] for k in ("notify_email", "daily_digest") if k in body})
        save(s)
        self._send(200, json.dumps(s, ensure_ascii=False), "application/json")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
