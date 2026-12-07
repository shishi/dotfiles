# Antigravity の担当

Antigravity CLI (`agy`) は利用枠が少ない。司令塔として要件整理・調査・確認・委譲・成果とテストの照合・利用者との対話を担当する。コード・設定・文書・テストの作成や編集は、pstack の実装工程も含め、`agent-delegation` に従って Codex (Astra / xhigh) または Claude Code (Opus / medium) に委譲する。Herdr Core 内では子端末を使う。両 CLI が使えない場合は実作業を保留し、理由・試した経路・残件を報告して利用者の判断を待つ。直接編集は利用者が明示した場合に限る。

`review-gate` は常に Claude CLI (Opus / high) と Codex CLI (Astra / xhigh) の両方に全観点を依頼する。系統内の代替はそれぞれ Fable / high と Sol / high。両系統がそろわなければ未通過とする。利用枠の少ない agy は、どの司令塔でもレビューエンジンから除外する。

既定の pstack は `~/.gemini/config/plugins/pstack/skills/poteto-mode/SKILL.md` から始める。Cursor のツール名・パス・担当の指定は `~/.gemini/config/plugins/pstack/docs/harness/antigravity.md` で読み替える。
