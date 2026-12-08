# Antigravity の担当

Antigravity CLI (`agy`) は利用枠が少ないため、司令塔として要件整理・短い直接確認・担当の割り当て・成果とテストの照合・利用者との対話に専念します。コード・設定・文書・テストの作成や編集は `agent-delegation` に従って Codex (Astra / xhigh) または Claude Code (Opus / medium) に委譲します。別担当に渡す調査・確認・受入・検証でもこのいずれかを選びます。pstack の読み取り調査・検証・パネル役と `user-acceptance` の受入担当も対象です。

組み込みの `invoke_subagent`・`define_subagent`・`run_workflow`・`swarm` は利用者が明示したときだけ使います。別 CLI に同等の機能がない画像生成 (`image-generator`) だけは例外です。並列作業では Herdr Core の担当別の子端末で委譲先の CLI を起動します。Core の外では複数のコマンドで起動します。両 CLI が使えない場合は委譲対象の作業を保留し、理由・試した経路・残件を報告して利用者の判断を待ちます。agy が直接編集するのは利用者が明示した場合に限ります。

`empirical-prompt-tuning` で挙動を測るときは、指定された CLI とモデルを使います。

`review-gate` の初回は Claude CLI (Opus / high) と Codex CLI (Astra / xhigh) の両方に spec-scope・correctness の両観点を依頼します。片系統の許容候補が尽きた場合は、`review-gate/references/recovery.md` に従って他方の CLI が全観点を独立に確認すれば通過できます。両 CLI とも使えないか、個別依頼で必須の系統を欠く場合は未通過です。どの司令塔でも agy をレビュー担当とその代替先から除外します。

既定の pstack は `~/.gemini/config/plugins/pstack/skills/poteto-mode/SKILL.md` から始めます。Cursor のツール名・パス・担当の指定は `~/.gemini/config/plugins/pstack/docs/harness/antigravity.md` で読み替えます。
