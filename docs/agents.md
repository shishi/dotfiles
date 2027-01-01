# エージェントの設定

Claude Code・Codex・Antigravity CLI・OpenCode は [共通指示](../agent-shared/AGENTS.md) と作業別の skill を使います。`setup.sh` は設定と共有ツールへのリンクを作成します。

```sh
bash setup.sh
```

Windows の PowerShell から実行する場合は[設定を配備する](setup.md)のコマンドを使います。

旧配置から更新した端末でも `bash setup.sh` を再実行してください。`~/.claude/CLAUDE.md`・`~/.codex/AGENTS.md`・`~/.gemini/config/AGENTS.md`・`$XDG_CONFIG_HOME/opencode/AGENTS.md` はすべて `agent-shared/AGENTS.md` を直接指します。OpenCode の既定の設定先は `~/.config/opencode/` です。リンクを通常ファイルで置き換えないよう、共通指示は `agent-shared/AGENTS.md` を直接編集してください。Claude Code だけに適用する指示は `claude/rules/` に置きます。

リンク先が異なる既存のエージェント用ディレクトリは `.back` に退避します。マウントされた `~/.claude` は保持します。fish・nvim・helix・Emacs・wezterm・ghostty をリンクする場合、既存の設定ディレクトリを `.back` に退避します。退避先がある場合は `.back.1` から順に空いている名前を使います。ghostty のリンクは macOS と Linux が対象です。

個別にリンクする通常ファイルは、配備元と内容が同じなら退避しません。Claude Code の `commands/` と `output-styles/`、OpenCode の `commands/` と `themes/` は新たにリンクしません。旧配置へのリンクが切れていれば `setup.sh` が外します。

旧リンク先に独自のコマンドやテーマが残っているときは、使い続けられるようにリンクを残します。この状態では編集内容が公開リポジトリ内に入ります。端末だけで使う場合は、リンク先の内容をリポジトリ外にコピーし、ホーム側のリンクだけを外して同じ場所にコピーしたディレクトリを置いてください。

## 構成

| 用途 | 場所 |
|---|---|
| 共通の指示 | `agent-shared/AGENTS.md` |
| Claude Code の圧縮指示 | `claude/rules/compact.md` |
| OpenCode の設定 | `opencode/` の `opencode.json`・`skills/`・`agent/`・`plugin/`・`kata` を `~/.config/opencode/` へ個別にリンクします。`cli.json` と `service.json` は端末ごとに管理します。 |
| 実行前ガードとイベント処理 | `agent-shared/hooks/` |
| 操作の判定ルールの元ファイルと生成 | `agent-shared/policy/action-policy.json`、`agent-shared/bin/apply-action-policy` |
| 作業別の手順 | [共有 skill](../agent-shared/skills/) に置きます。OpenCode のコマンドは [プラグイン](../opencode/plugin/shared-skills.js) が登録します。 |
| 外部から取り込んだ skill・ファイル・節を表示 | `python3 agent-shared/bin/skill-sources.py` |
| モデル間の委譲 | [agent-delegation](../agent-shared/skills/agent-delegation/SKILL.md) |
| 独立レビュー | [review-gate](../agent-shared/skills/review-gate/SKILL.md)、[cross-cli-review](../agent-shared/skills/cross-cli-review/SKILL.md) |

## 共有する skill を追加・変更・削除する

`agent-shared/skills/<名前>/SKILL.md` を編集します。標準の配置では初回の `bash setup.sh` で共有フォルダー全体をリンクするので、追加・変更・削除のたびに配備し直す必要はありません。起動中のツールが一覧を保持している場合は、ツール側で読み直してください。

| ツール | 同じフォルダーを読む入口 |
|---|---|
| Claude Code | `~/.claude/skills/` |
| Codex | `~/.codex/skills/` |
| OpenCode | `~/.agents/skills/` |
| Antigravity | [skills.json](../antigravity/skills.json) が指定する `~/.agent-shared/skills/` |

以前の配置にツール専用の skill・独自版・別名リンクがある場合は、フォルダーを置き換えるとそれらが使えなくなります。そのツールだけは専用のファイルやリンクを残して共有分を個別にリンクします。この場合は共有 skill の追加・削除後に `bash setup.sh` を実行してください。

### Codex の内蔵 skill

Codex は起動時に `~/.codex/skills/.system/` を作成・更新します。標準の配置では `agent-shared/skills/.system/` にも見えます。個別にリンクしている場合、Codex は自分のフォルダー内の `.system/` を使います。どちらも Git の管理対象外で、`setup.sh` は内蔵版を生成・更新しません。

初回と更新直後は、Codex を 1 つ起動して初期化が終わってから並列起動してください。展開済みの印だけが残ると、欠けたファイルを Codex が復元しないことがあります。その場合は同じフォルダーを使う Codex を終了し、`.system/` だけを共有フォルダーの外に移してから起動し直してください。

## 共通フックの登録

[機能一覧](../agent-shared/hooks.json) にある処理を各製品の設定から呼びます。製品専用の変換処理や補助ファイルは各製品のディレクトリに置きます。例えば Claude Code は補助ファイルの場所を引数で渡します。共有スクリプトから他製品のフックを探す必要はありません。

| 製品 | 登録先 | 共通処理との接続 |
|---|---|---|
| Claude Code | [settings.json](../claude/settings.json) | 起動時の記憶を出力上限に合わせて分割し、停止後はバックグラウンドで監視します。 |
| Codex | [hooks.json](../codex/hooks.json) | 未完了の処理があれば終了を保留します。登録順を変えると再承認が必要になります。 |
| Antigravity | [hooks.json](../antigravity/hooks.json) | [変換処理](../antigravity/hooks/antigravity-hook.py) が記憶検索と手順書の案内を同じ入力にまとめます。停止時に kata の検証が残っていれば続行を求めます。圧縮後の復旧案内はありません。 |
| OpenCode | [サーバープラグイン](../opencode/plugin/shared-hooks.js) | モデルへの送信時に案内を添え、シェルの実行後に書き込みの確認結果を返します。待機時に kata の検証が残っていれば同じ会話に続行を求めます。 |

### OpenCode で記憶を使うモデルを選ぶ

既定では記憶の自動注入は無効です。OpenCode サーバーの起動環境に、記憶を渡すモデルの一覧と一括スイッチを設定します。次の例では 2 モデルを登録し、注入を止めておきます。

```sh
export OPENCODE_MEMORY_MODELS="provider-a/model-a,provider-b/model-b"
export OPENCODE_MEMORY_ENABLED=Disable
```

一覧を残したまま `Enable` に変えると、提供元 ID とモデル ID が完全に一致する場合だけ、記憶と検索結果を渡します。変更は起動済みのサーバーには届きません。設定した環境からサーバーを起動し直してください。`opencode --standalone` では起動ごとにその環境を使います。Herdr の案内もサーバー起動時の環境に従います。

- 一覧はカンマで区切ります。各項目の前後の空白は無視します。空の一覧ではどのモデルにも渡しません。
- スイッチは大文字・小文字を区別せず、`Enable` と `true` で有効になります。新しい一覧を使う場合は、それ以外の値（`Disable`・`false` など）や未設定で無効です。
- 従来の `OPENCODE_MEMORY_MODEL` だけを指定した場合は引き続きその 1 モデルで有効です。一括スイッチで停止できます。`OPENCODE_MEMORY_MODELS` を設定すると、空でも従来の指定は使いません。

モデル ID だけでは接続先を検証できません。プロジェクト設定を含めて送信先と送信範囲を確認してください。無効時は手動取得も控えるように伝えますが、ファイルの読み取り権限は変わりません。過去のツール出力は履歴に残るため、記憶を渡せないモデルを使うときは新しい会話を始めてください。

OpenCode は圧縮を開始した会話で次の送信時に履歴の先頭 ID が変わっていれば、復旧案内を一度渡します。入力本文の書き換えは会話履歴に残るため、案内は送信時の `context` に追加します。[OpenCode のフック仕様](https://opencode.ai/docs/build/plugins/server)

### 製品の追加と削除

1. 製品の設定またはプラグインを用意し、`setup.sh` で配備先を指定します。製品を外すときは対応する登録、配備処理、下記の定義を一緒に取り除きます。配備済みのリンクはリンク先を確かめ、その製品用に作成したものだけを外します。履歴と共有ディレクトリは残します。
2. `<製品>/hooks/capabilities.json` の `features` に全機能を記載します。配備先が `~/.<製品>` と異なる場合は、ホームからの相対パスを `home` に指定します。[直接呼び出す場合](../claude/hooks/capabilities.json) はイベント名に必要なマッチャーと引数を添えます。[変換する場合](../antigravity/hooks/capabilities.json) は変換先の操作名、[プラグインの場合](../opencode/hooks/capabilities.json) はイベント名を指定します。固有処理は `native`、非対応は `unsupported`、対象外は `inapplicable` で理由や処理名を示します。
3. `python3 agent-shared/bin/check-agent-hooks.py` で登録の過不足と重複を確認します。関連ファイルの commit 時にもステージした内容を検査します。実際の出力は各製品の起動・入力・ツール実行で確認してください。登録検査だけではプラグインの処理内容や端末ごとの承認状態は分かりません。

## Antigravity CLI

`setup.sh` は `~/.gemini/config/` の `AGENTS.md`・`GEMINI.md`・`skills.json`・`hooks/`・`hooks.json` と `plugins/kata` を個別にリンクします。旧 `plugins/pstack` がシンボリックリンクなら取り除きます。既存のファイルは `.back` に、既存の `plugins/kata` ディレクトリはプラグインの検索対象外にある `~/.gemini/config/kata.back` に退避します。退避先があれば番号を付けます。読み込む共有 skill と除外する項目は [skills.json](../antigravity/skills.json) で指定します。

CLI は `~/.gemini/antigravity-cli/settings.json` から[共通設定](../antigravity/settings.json)を読みます。`setup.sh` は既存の拒否・許可ルール、モデル、信頼済みの作業場所を稼働設定に引き継ぎます。元のファイルを `.back` に退避してからリンクします。共通設定では `auto` モードと権限プリセット `always-proceed` を使い、ターミナルの sandbox を切ります。個別の確認・拒否ルールに該当しなければ、CLI はターミナルコマンド・Web リクエスト・MCP ツールを確認なしで実行します。個別のルールはプリセットより優先されます。共通設定では `git status` を許可します。`sudo` などの高リスクな操作は、静的な拒否ルールではなく下の `agy-safety-hook` が判定します。以前の共通設定にあった `sudo` の拒否ルールは、`setup.sh` が稼働設定から取り除きます。[権限規則](https://antigravity.google/docs/cli-permissions)

[入力履歴の保存件数](https://antigravity.google/schemas/v1/settings.json)を `historySize: 0` にしています。CLI は終了時に以前の入力履歴も消します。作業履歴の収集に使う `brain/` の会話ログと `conversation_summaries.db` は残ります。過去の発言や操作は[個人記憶と作業履歴の SQLite](memory-sqlite.md) だけで検索します。SQLite にない情報を元の会話や要約で補いません。

`setup.sh` は以前のセットアップが移行元に付けた書き込み許可だけを取り消します。本人が追加した許可は残します。

Git の clean フィルターは実行モード・権限プリセット・sandbox・入力履歴の保存件数と、共通の許可・拒否ルールを取り込みます。共通ルールを追加するときは、設定と[フィルター](../agent-shared/bin/antigravity-settings-filter.py)の `PUBLIC_RULES` を一緒に更新します。追加したルール、信頼済みの作業場所、モデルやアカウントなどの端末設定は Git の管理外です。フィルターは稼働中の設定を `${XDG_STATE_HOME:-$HOME/.local/state}/antigravity-settings/` に控えます。checkout 時は smudge フィルターが共通設定に端末設定を戻します。

Antigravity は共通指示と [固有の指示](../antigravity/GEMINI.md) を読み、監督と判断に専念します。担当は要件整理・委譲の組み立て・成果とテストの照合・採否・利用者との対話です。調査・作成・編集・確認・受入・検証の実作業は、短くても[委譲の手順](../agent-shared/skills/agent-delegation/SKILL.md)に従って外部の Codex CLI または Claude Code CLI に委譲します。委譲の手順にあるモデル指定は、Antigravity 内部のモデル選択や組み込みサブエージェントではなく、この外部 CLI を起動するときに使います。

並列作業では Herdr Core の複数の子端末か複数のコマンドで委譲先の CLI を起動します。組み込みの `invoke_subagent`・`define_subagent`・`run_workflow`・`swarm` は利用者が明示したときだけ使います。別 CLI に同等の機能がない画像生成 (`image-generator`) だけは例外です。Antigravity が調査・作成・編集・確認・受入・検証を直接実行するのは、利用者が Antigravity 自身の直接実行を明示した場合だけです。それ以外で両 CLI が使えない場合は委譲対象の作業を保留し、理由・試した経路・残件を利用者に報告して判断を待ちます。

`empirical-prompt-tuning` は挙動を測る対象に指定された CLI とモデルを使います。[review-gate](../agent-shared/skills/review-gate/SKILL.md) の初回は Claude CLI と Codex CLI に spec-scope・correctness の両観点を依頼します。片系統の許容候補が尽きた場合は、[復旧手順](../agent-shared/skills/review-gate/references/recovery.md)に従って他方の CLI が全観点を独立に確認すれば通過できます。両 CLI とも使えないか、個別依頼で必須の系統を欠く場合は自己代替せず未通過とします。Antigravity はレビュー担当とその代替先から外します。

[hooks.json](../antigravity/hooks.json) は Bash ラッパーを呼び出し、Python 3 で共有 hook の出力を Antigravity 用の JSON に変換します。起動時には共有の記憶・kata の入口・Herdr Core の端末内なら操作案内を渡します。同じ文面でも次のターンには再検索します。個人記憶の DB が読めないときは、警告を添えて入力をモデルに渡します。秘密情報の検査などでフック自体が失敗すると、エラーを表示してモデルの呼び出しを止めます。

`run_command` で Git や GitHub に書き込むと、`PostToolUse` で共有 hook が確認した結果を会話ごとに保存します。PR や issue の URL はツールの実行結果からも取得します。編集・コメント対象の URL が分からなければ、作業ディレクトリと指定先を使って `gh` に問い合わせます。ツール終了時には空の JSON を返し、`PostInvocation` で保存した通知を一度だけ渡します。

`run_command`・`write_file`・`edit_file` の前には、`PreToolUse` で `agy-safety-hook` が操作を判定します。普段の操作は許可し、高リスクな操作は判定役のモデルに回します。判定役を待つ上限は 75 秒なので、hook の `timeout` は 90 秒にしています。コマンドが PATH に無い端末では許可を返し、操作を止めません。コマンドと設定は Home Manager などの環境管理側から配ります。

## 操作の判定ルール

Claude Code は auto mode の組み込みルール、Codex は Auto-review の組み込みポリシーで判定します。独自ポリシーは `agent-shared/policy/action-policy.json` の `enabled` を `false` にして一時停止しています。

Claude Code が確認を求めたときは利用者が回答します。両 CLI とも起動時に独自ルールを生成しません。以前の上書きを取り除くには、停止中に Python 3.11 以降で `python3 agent-shared/bin/apply-action-policy` を実行します。`--check` で設定との差分を確認できます。

### 独自ポリシーを再開する

`enabled` を `true` にして `python3 agent-shared/bin/apply-action-policy` を実行すると、Claude Code の `autoMode` を生成します。Codex にも適用する場合は、生成前に `codex_custom_policy` も `true` にします。生成器は `codex debug models` から取得した組み込みポリシーに独自ルールを加えて `[auto_review].policy` を置き換えます。Codex 更新後は `python3 agent-shared/bin/apply-action-policy --codex` で再生成し、新しいセッションを開始してください。

独自ルールは `action-policy.json` の `rules` に定義します。片方の CLI にだけ渡す規則は `targets` で指定します。依頼のない push を止める独自ルールは、`disabled` を付けて戻し方と一緒に残しています。

独自ルールは、エージェント自身が作業を続けられなくなる操作を止めます。ほかのセッションの未コミット変更を捨てる操作と、dotfiles が配備する skill フォルダーへ `managed-skills.sh` を通さずに skill を入れる操作も止めます。利用者自身のリポジトリへの通常の push、Claude Code と Codex への委譲・レビュー、同じ会話で承認済みの操作の繰り返しは許可します。Antigravity への一般作業の委譲は、利用者が委譲先を明示した場合に許可します。削除、履歴の書き換え、公開先への公開には承認を持ち越しません。通常の push を許可する宛先に組織や他人のリポジトリは含まれず、force push や push する内容は引き続き審査します。

Claude Code の `allow` は、組み込みルールを `$defaults` で取り込みます。組み込みの `allow` は `soft_deny` に足した規則より優先されるため、組み込みの `allow` を外す場合は `drop_default_allow` にそのラベルを書きます。その場合は組み込みの一覧から該当するルールを除いた全文を生成します。`classifyAllShell` で、シェルコマンドが `permissions.allow` に一致したときも auto mode の分類器を通します。

同梱ポリシーのライセンスは [Apache License 2.0](../agent-shared/policy/codex-policy.LICENSE) です。

外部への書き込み後は `outward-write-readback.sh` が対応する内容の取得結果を通知します。

## commit 時の検査

`setup.sh` は、この checkout の通常の `git commit` に検査を登録します。pre-commit は可搬性・master 以外のブランチでの commit・競合マーカー・gitleaks による秘密情報を検査します。既存ファイルの改行コードの切り替えと、CRLF の新しいファイル (HEAD にある最も近い祖先のディレクトリの下に同じ拡張子の CRLF ファイルがあれば認める。ルート直下は認めない) も止めます。`agent-shared/skills` の形 (`tests/skill-lint.py`) と reviewer 定義の同期、操作の判定ルールの生成物とのずれも検査します。生成物は stage した内容の写しで検査するので、別セッションの未コミット変更では止まりません。hook の既定の配置先は Git の共通ディレクトリ内の `hooks` です。通常は `.git/hooks` です。`agent-shared/git-hooks/` を変えたら `bash agent-shared/bin/install-dotfiles-hooks.sh` を再実行します。

エージェント (Claude Code・Codex・Antigravity) の commit は、どの repo でも個人の git 設定の hook が検査します。`.gitconfig.*` の `hook.agent-commit-msg` は、件名を Conventional Commit の形式と 50 字未満で検査します。`hook.agent-pre-commit` は、stage した Markdown の追加した行を writing-prose の日本語の表記で検査します。Cargo の repo に新しく追加した mod.rs と、ADR の置き換えで互いのリンクが無いことも止めます。Claude Code は `CLAUDECODE`、Codex は `CODEX_THREAD_ID` で判定します。Antigravity は `ANTIGRAVITY_AGENT` か `ANTIGRAVITY_CONVERSATION_ID` のどちらかに値があれば対象です。どの変数も空なら、人手の commit としてこれらの検査を省きます。エージェントの `!` によるシェル実行やエージェントが起動した端末はこの環境変数を引き継ぐので、そこでの commit も検査されます。個人記憶の repo と、merge・cherry-pick・revert の途中の commit は検査しません。設定による hook は Git 2.54 以降で動き、それより前の Git では検査されません。
作業ツリーやリポジトリで `core.hooksPath` を指定している場合は、その順で配置先を決めます。配置先に既存の pre-commit hook があれば保存し、検査に成功した後に呼び出します。
グローバル設定やシステム設定だけで指定した共有ディレクトリには書き込みません。共有設定が有効な場合、セットアップはこのリポジトリだけに中継用の `core.hooksPath` を設定します。コミット時は dotfiles の検査が通った後に共有 hook を呼びます。中継用のファイルは `~/.local/share/dotfiles/git-hooks/` に置き、実行時に共有先を調べます。

`setup.sh` は OS 別の Git 設定を `~/.gitconfig.dotfiles` にリンクし、`~/.gitconfig` から読み込みます。端末固有の設定は `~/.gitconfig` に残ります。`git config --global` で値を追加しても、リンク先のファイルは変わりません。

検査対象は作業ツリーではなく stage 済みの内容です。追加・変更した symlink はリポジトリ内の
追跡対象を相対パスで参照する必要があります。Claude Code・Codex・Antigravity の hook 設定に追加したコマンドの
直接の引数にも、`/dev/null` 以外の絶対パスを書けません。実行時のホームディレクトリや PATH から解決します。
Hunk の手順も、固定した配布先への symlink ではなく、実行版の `hunk skill show` から取得します。

拒否時は対象ファイルを表示します。エージェントが修正して stage し直し、同じ commit を再実行します。
この検査はコマンドの直接の引数と symlink の参照を扱います。入れ子のスクリプトの本文や、実行時に
組み立てる値は解析しません。生成処理による作業ツリーへの書き込みを
止めるものではなく、変更の目的・既存機能との整合性は引き続き独立レビューで確かめます。

## skill の由来と編集先

外部から取り込んだ範囲と出典は、repo のルートで次のコマンドを実行すると確認できます。

```sh
python3 agent-shared/bin/skill-sources.py
```

自作 skill を追加するだけなら登録作業はありません。初めて扱う skill は配備先の実ファイル、Git の履歴・初版、必要なら前身を調べます。表に記載がないだけで自作と判断せず、自作と確認できた箇所を編集します。由来が確定しない箇所は読み取りに留めます。

- [自動取得の manifest](../agent-shared/managed-skills.tsv) にある skill は [managed-skills](../agent-shared/skills/managed-skills/SKILL.md) で更新します。`fork` した共有版は `agent-shared/skills/<名前>` で編集します。特定の CLI だけが使う旧登録では `claude/skills/<名前>` または `codex/skills/<名前>` が編集先です。配布元と取り込み範囲はその隣の `<名前>.skill-source` に記録されます。
- 個別に外部の本文・補助ファイル・節を取り込む場合は、その出典が分かる時点で、実体の隣の `<名前>.skill-source` に一度記録します。ファイルは skill ディレクトリの隣に置きます。1 行に「skill 内の相対パス（全体は `./`）・取り込んだ範囲・出典 URL」をタブ区切りで書きます。skill 名や対象ファイルを移すときは出典も移し、範囲を外すときは対応する宣言を消します。
- 整理中は、記録された外部の部分を比較に使います。翻案版の更新を頼まれた場合は、上流の差分を確認して Git 管理中のローカル版に必要な変更を取り込みます。配布物の写しは更新時に差し替えます。
- Herdr の生成元は各 CLI の手引きで、この repo が加える説明は [overlay](../agent-shared/skill-overlays) にあります。Hunk のように CLI から手引きを読む入口では、入口と CLI が返す本文の由来を分けます。

出典表は直接編集しません。ローカルの表は次の時点で更新されます。同じ内容なら書き直しません。

- セットアップと fork の完了時
- 出典の変更や skill ファイルの増減・移動を含む commit の直前
- checkout・merge の後

checkout・merge ではセットアップ時に Git の管理領域に配置した生成器を使います。保存先は `git rev-parse --git-path skill-sources.tsv` で確認できます。表は Git のステージに追加されません。冒頭のコマンドでは commit 前の手元の変更もすぐに確認できます。設定から複数の hook を登録できない旧版の Git で既存の post-checkout または post-merge がある場合、インストーラーはその hook を保持し、追加できなかったイベント名を表示します。

配布元の著作権表示と過去の出典は `agent-shared/skills/*.LICENSE` と[追加の出典・ライセンス表示](../agent-shared/skill-sources.NOTICE)にあります。plugin と Codex の system skill の修復は [skill-source-overrides](../agent-shared/skills/skill-source-overrides/SKILL.md) に従います。

## 外部 skill

導入・同期・削除・fork の手順は [managed-skills](../agent-shared/skills/managed-skills/SKILL.md) にあります。

### Herdr の skill

Herdr Core の端末で作業すると、エージェントは独立して進められる仕事を子端末に割り当て、親から進捗を確認して結果を回収します。作業や成果を画面に表示する依頼には Herdr App を使います。委譲の判断は [agent-delegation](../agent-shared/skills/agent-delegation/SKILL.md)、端末と画面の手順は生成された各 skill にあります。

herdr-core と herdr-app の skill は、各 CLI が `--skill` で出力する手引きを本文にして、`setup.sh` が生成します。手引きは端末に入っている CLI の版で変わるため、生成した SKILL.md は Git で管理しません。いつ使うかを決める description と、この repo の補足は `agent-shared/skill-overlays/<skill 名>.md` に書き、手引きの前に置きます。上流の手引きを取り込み直しても、この上書きは毎回重なります。CLI を更新したら、次のコマンドで手引きを取り込みます。

```sh
bash ~/.agent-shared/bin/herdr-skills.sh sync
```

CLI が入っていない端末では何もしません。手引きを取得できなかったときは、既存の skill を残して失敗を報告します。生成した skill は Git に含まれません。そのため、clone した直後の端末やこの仕組みを取り込んだ直後の端末では、`setup.sh` か上のコマンドを実行するまで herdr-core と herdr-app の skill がありません。

## MCP サーバー

Antigravity の非公開の接続先と認証情報は、端末ローカルの `~/.gemini/config/mcp_config.json` に置きます。`setup.sh` の再実行後もこのファイルを使えます。dotfiles で管理するのは公開できる MCP サーバーだけです。必要に応じて plugin の `mcp_config.json` で配布します。

Claude Code の MCP サーバーは `agent-shared/private-mcp/` のローカル plugin で宣言します。`setup.sh` の `private-mcp-install.sh` がこのディレクトリをローカル marketplace（`private-mcp-local`）として登録し、`private-mcp@private-mcp-local` を入れます。登録後は marketplace のパスを相対表記へ寄せます（`relativize-claude-marketplaces.py`）。設定ファイルには相対パスのまま記録でき、絶対パスは可搬性検査で拒否されます。Codex はこの plugin を読み込まないため、Codex で MCP を使う場合は別途そちらの設定が要ります。

サーバーを足すときは、`agent-shared/private-mcp/.mcp.json` の `mcpServers` に 1 つ追加します。接続先を公開できない場合は、`plugin.json` の `userConfig` にキーを 1 つ足し、`sensitive: true` を付けます。この指定を外すと、Claude Code は値を `claude/settings.json` の `pluginConfigs` に書き込みます。このファイルは公開 repo の実ファイルです。

接続先の値は端末ごとに 1 回入れます。

```sh
echo '{"slate_url":"<URL>"}' | claude plugin configure private-mcp@private-mcp-local --values-stdin
```

`sensitive` を付けたキーの値は `~/.claude/.credentials.json` に入るため、Git の管理外です。宣言と値の反映には、Claude Code の再起動か `/reload-plugins` が要ります。

Codex で slate を使う場合は、`codex mcp add slate --url "<URL>"` で `[mcp_servers.slate]` テーブルを足します。URL 欄の環境変数展開はされないため値をそのまま書きますが、`clean-codex-config.sh` がこの表を端末の控え（`~/.local/state/codex-config/trust.toml`）へ退避してコミットから落とし、checkout 時に戻します。モデル指定（Claude の `model`、Codex の `model` と `model_reasoning_effort`）も端末ごとの状態として同じフィルターで除外し、控えから戻します。

この plugin は skill ではなく外部から取り込んだものでもないため、`.skill-source` による出典の記録は要りません。Codex は別の仕組みで MCP サーバーを設定するので、この plugin を読み込むのは Claude Code だけです。

## 記憶

各端末で `bash setup.sh` を実行すると、個人記憶の保存先を用意し、新しく始める会話の自動保存を有効にします。必要な Python と起動環境は[セットアップの前提](memory-sqlite.md#実行環境を確認する)を参照してください。

[開発メモ](memory-sqlite.md#開発メモを保存する)は個人記憶と同じ DB に保存します。会話と操作の記録は別の DB に自動収集します。どちらもオフラインで読み書きできます。[両方の DB の同期](memory-sqlite.md#両方の-db-をまとめて同期する)と[個人記憶の定時整理](memory-sqlite.md#定時整理を設定する)は別々に有効にします。

会話の開始時に全体の方針と現在のプロジェクトの記憶を読み込みます。話題別の文書からは、全体または現在のプロジェクトに適用する決定の本文だけを加えます。文書の残りは必要なときに取得できます。索引が出力上限に収まらない場合や内容が変わった場合は、入力時に渡します。

入力のたびにフックが個人記憶の候補を示します。候補の語句が一致しても、依頼に関係があるかは本文の条件を読んで判断します。エージェントは直前の会話から省略された対象を補い、誤変換や表記の違いを直して、毎回検索し直します。候補がすでに出ていても同じです。検索語を複数指定すると、そろって現れる文書を優先します。索引からも必要な文書を選び、相対パスで本文を取得します。

入力時のフックは作業履歴を検索しません。過去の発言や操作を確認する必要があるときに、エージェントが[対象プロジェクトの履歴を検索します](memory-sqlite.md#必要なときに作業履歴を検索する)。

Claude Code では、全体方針を `core` が渡します。出力上限を超えるときは、後半を `rules` が話題別の決定と一緒に渡します。プロジェクトの記憶は `project` が渡します。全文が収まらない場合や同じ版の続きが届かない場合は、表示されたコマンドで起動時と同じ版の本文を取得します。

Windows の PowerShell では、次のように検索処理を直接呼びます。`python3` で起動できない場合は、フックに表示された Python の実行ファイルか `python` を使います。

```powershell
python3 -B "$HOME/.agent-shared/hooks/lib/search-memory.py" search '個人記憶 同期'
python3 -B "$HOME/.agent-shared/hooks/lib/search-memory.py" lookup MEMORY.md
python3 -B "$HOME/.agent-shared/hooks/lib/search-memory.py" lookup CORE.md
```

Git Bash・macOS・Linux では、次のスクリプトが同じ検索処理に引数を渡します。

```sh
bash ~/.agent-shared/hooks/inject-memory.sh search '個人記憶 同期'
bash ~/.agent-shared/hooks/inject-memory.sh lookup MEMORY.md
bash ~/.agent-shared/hooks/inject-memory.sh lookup CORE.md
```

`search` は候補を一覧にします。`lookup` は文書のパスを指定すると全文を、検索語を指定すると関連する本文を返します。複数のパスのうち一部が見つからないときは、その名前を示して残りを取得します。節だけが返った場合や本文の上限を超えた場合は、表示に従って必要な文書を取り直します。個人記憶が無効なモデルでは検索も保存もしません。

現在の方針は、同じ Markdown の中で適用範囲とキーを持つ決定として保存します。たとえば `~/.agent-shared/bin/memory-decision get KEY --scope project:SLUG` は、そのプロジェクトで使う値を返します。個別の値がなければ全体の値を使います。経験は、当時の条件と結果を含む文章として残ります。各 CLI は、会話に届く共通の索引から必要な事例を選び、本文を読んで判断します。

プロジェクトは Git の `origin` から識別します。SSH と HTTPS で同じ接続先を指定した clone は同じ記憶を読みます。GitHub では所有者名とリポジトリ名の大文字・小文字が違う表記も同じ記憶を読みます。

`origin` から識別できないリポジトリでは、各端末で `git config --local agentMemory.projectId <ID>` に同じ値を設定します。英数字・ピリオド・ハイフン・アンダースコアからなる単独の ID で、接続先を持たないリポジトリを識別できます。既存の接続先と同じ記憶を選ぶには、記憶の `repository` と同じ `ホスト名/所有者/リポジトリ名` を指定します。この値は記憶の選択にだけ使います。

旧形式のプロジェクト記憶を移行するときは、既存のファイルの frontmatter に、認証情報を除いた `repository: ホスト名/所有者/リポジトリ名` を設定します。単独の ID を使う場合は `repository: local:<ID>`、特定の作業ディレクトリに限る場合は `repository: directory:<絶対パス>` を設定します。移行が揃った版に `projects/.repository-routing-v1` を置くと、接続先や適用範囲を確認できない旧形式のファイルを自動選択の対象から外します。

## 作業ワークフロー

Claude Code・Codex・Antigravity・OpenCode は kata の `kata-mode` を開いて依頼に合うプレイブックを選びます。利用者から直接指定する場合は Claude Code の `/kata:kata-mode` と Codex の `$kata:kata-mode` が入口です。

- Claude Code は `kata@kata-local` を使います。[kata の Claude Code 用生成物](../agent-shared/kata/dist/claude)（共通変換を適用したツリー、その中の `docs/harness/claude-code.md` が読み替え表）をローカル marketplace として登録します。`setup.sh` の `kata-claude-install.sh` が登録と導入を行います。
- Codex は `kata@kata-codex` を使います。[kata の Codex 用生成物](../agent-shared/kata/dist/codex) をローカル marketplace として登録します。`setup.sh` の `kata-codex-install.sh` が登録と導入を行います。上流で手動起動に限る skill は `agents/openai.yaml` で暗黙の呼び出しを止め、`kata-agent` と `comment-sicko` は `codex/agents/` に通常ファイルとして生成します。Codex が役割を適用するときにファイルのシンボリックリンクを開けないためです。
- Antigravity は `~/.gemini/config/plugins/kata/skills/kata-mode/SKILL.md` を開きます。同じ上流コミットから kata 共通変換を適用してネイティブプラグインを生成し（`agent-shared/kata/dist/antigravity`）、[Antigravity 用の読み替え表](../agent-shared/kata/dist/antigravity.md) でツール・担当・パスを対応づけます。`setup.sh` がリンクを切り替えます。
- OpenCode は `agent-shared/kata/dist/opencode` へのリンクから kata の skill と agent を読み込みます。`opencode/plugin/shared-skills.js` が共有 skill と kata の skill をスラッシュコマンドとして登録します。`/kata-mode` で kata を起動し、`/review-gate` で独立レビューを依頼できます。旧登録で Claude Code 専用にした skill も OpenCode の互換機能で一覧に表示されますが、スラッシュコマンドには登録されません。
- `deslop` は上流の `cursor-team-kit` にあり、共有プールに managed skill として入れます。Antigravity も共有 skill として読み込みます。

上流を更新するときは、`node agent-shared/kata/scripts/sync.mjs --update-pin` で検証を通った候補を採用し、`node agent-shared/kata/scripts/build.mjs` で 4 版を生成し直します。[上流の更新手順](../agent-shared/kata/docs/maintenance.md#上流の更新)に従って検証します。Codex は `bash agent-shared/bin/kata-codex-install.sh` で、Claude Code は `bash agent-shared/bin/kata-claude-install.sh` で入れ直します。OpenCode と Antigravity はリンク先の生成物を読みます。

「レビューして」と頼むと、各 CLI は `review-gate` を使います。自作 skill に取り入れた Superpowers の手順やスクリプトを更新するときは、出典表にある取り込み範囲を上流と照合します。

派生版の kata は [agent-shared/kata](../agent-shared/kata/README.md) にあります。4 版とも上流の写しに共通変換を適用します。既存の `review-gate` と設計比較に限定した Arena を使い、子には `scoped`・`full` のいずれかで文脈を渡します。dotfiles の共有 skill の実体は `agent-shared/skills/` にあり、各 CLI の配備先リンクから参照します。

切替前のスキル・フック・設定はコミット `e4b0c669cd206362acece88518612a59db34f8ed` から取り出せます。ローカルの退避タグは `kata-before-poteto-e4b0c66` です。復元する場合は、隔離したクローンで切替コミットの逆差分を確認し、その後の変更と重なる箇所を調整してから反映します。Codex は復元後に `/hooks` で状態を確認してください。既存の作業メモは元の場所にあります。切替前の hook 登録を保持したセッション向けには、無処理の入口と Codex の監視だけを中継する入口を残します。新しいセッションは新しい入口から始めてください。

## コンテキストの圧縮

圧縮の要約に残す内容は、Claude Code では `claude/rules/compact.md` の「Compact Instructions」で指定します (採用・却下した案と理由・現在の段階・承認範囲・任せた作業の状態)。Codex は OpenAI のサーバー側で圧縮するため、`compact_prompt` は使われず、要約の中身を指定できません。

圧縮の直後には、両エージェントで `agent-shared/hooks/compaction-recovery.sh` が SessionStart hook (matcher `compact`) として動きます。追加のコンテキストとして、次の 3 点を渡します。

- 要約を次の行動の指示として扱わないこと
- 計画とルールを正とすること
- 圧縮だけを理由に承認を求め直さないこと

引数 `claude` / `codex` で、現在の作業を確かめる手段 (TaskList / 計画) を切り替えます。

## kata の入口を渡すフック

kata の入口 (`kata-mode`) は手動起動専用で、skill の一覧に出ません。[kata-entry.sh](../agent-shared/hooks/kata-entry.sh) が本文を会話に直接渡し、エージェントが開き忘れても kata の手順で始められるようにします。手動起動専用の設定は残し、自動で渡す役割はこのフックだけが担います。設定を外すと、届いた本文をもう一度開いたり、委譲された子が自分で開いて計画や再委譲を始めたりするためです。本文には、読み替え表と依頼に合う playbook を作業前に読む指示と、相対リンクの基準になるパスを添えます。

| 製品 | 渡す時点 |
| --- | --- |
| Claude Code | 起動・`/clear`・圧縮の直後。追加コンテキストが 1 万文字を超えると先頭しか届かないため、2 回に分けて渡します |
| Codex | 起動・`/clear`・圧縮の直後。登録を変えたときは `/hooks` で信頼し直すまで届きません |
| OpenCode | モデルへの送信ごと。会話の履歴には残りません |
| Antigravity | 会話の開始時。圧縮の完了を知らせるイベントがないため、圧縮後には渡し直しません |

Claude Code と Codex は、会話を再開したときには渡しません。元の会話で渡した本文が残っているためです。フックの導入前や、Codex でフックを信頼する前に始めた会話には本文が残っていません。その会話を続ける場合は、`/kata:kata-mode`（Codex は `$kata:kata-mode`）で開きます。Codex でフックを信頼したあとなら、圧縮の直後にも届きます。`/clear` で新しく始めた会話には最初から届きます。

委譲された子には渡しません。別のプロセスで起動する子は `AGENT_DELEGATED_SESSION=1` か T3 Code のスレッド ID で、OpenCode と Antigravity の内蔵の子は親の会話の ID で見分けます。一行だけを出力させる `claude -p` のように kata が要らない起動にも、この環境変数を付けてください。

本文が届くまでほかのツールを止める方式は採りません。判定用の子が結果を返せなくなるうえ、ツールを使わない回答には働かないためです。

## skill を開かせる注記

4 製品は [同じフック](../agent-shared/hooks/skill-check-note.sh) から、回答や作業の前に必要な手順書を開くよう案内を受け取ります。Claude Code は Skill ツールを使い、ほかの 3 製品は一覧のパスからシェルで読みます。記憶の検索は別に実行するため、案内を止めても検索は続きます。

Windows では、このフックが入力時に [Windows の実行手順書](../agent-shared/skills/windows-script-diagnostics/SKILL.md) の全文を添えます。作業の途中で実行先が変わるため、入力の文言で判定しません。エージェントは同じ入力に続く各操作にも手順を適用します。別の OS から Windows へ接続する場合や、フックが動かない場合は、共通指示に従って実行前に本文を開きます。

注記の有無を比べるときは、同じ場面の会話を複製し、注記なしの側だけ `SKILL_CHECK_NOTE=off` で対象の CLI を起動します。両側で CLI が起動し、利用者の依頼を受け取ったことを確認してください。必要な判断の前に skill の本文が届いたか、依頼した成果が得られたかをそれぞれ確かめます。詳しい手順は [empirical-prompt-tuning](../agent-shared/skills/empirical-prompt-tuning/SKILL.md) にあります。

## バックグラウンド処理の確認

対象は Codex、Claude Code、OpenCode と Antigravity です。Linux の対話型 fish から起動すると、[起動処理](../agent-shared/bin/agent-recover)が CLI の終了まで待ちます。Linux がメモリ不足でそのプロセスを終了し、同じ会話の最新の仕事が kata に実行中または一部完了として残っているときは、同じ端末で一度だけその会話を再開します。再開後は実行済みの操作と残りの条件を照合します。承認待ちや中止を記録した仕事、委譲先、非対話のコマンドは再開しません。

自動再開には、起動フックから届く会話 ID と、カーネルの記録を `journalctl -k` で読める権限が必要です。OpenCode で別のサーバーを使うと会話 ID が届かないため、同じ端末で使う場合は `opencode --standalone` で起動します。引数を引き継げない起動や、監視側も終了した場合は自動再開しません。fish の設定を読み込む前から起動していた CLI には、次回起動時に適用されます。

監視 hook は、エージェントがバックグラウンドのタスク (シェルのコマンド・子エージェント) を起動したまま、結果を待つだけになる状態を防ぎます。確認は、ターンの終了から 10 分後・その 20 分後・その 40 分後と、以後 40 分ごとに行います。間隔を 60 分以下に保つのは、Codex で待機から戻ったエージェントが 1 時間のプロンプトキャッシュを使えるようにするためです。Claude Code では進んでいる間はエージェントを起こさないため、2 回目以降の確認で起こした場合はキャッシュが切れていることがあります。

Claude Code では `task-monitor.sh claude stop ~/.claude/hooks/lib` が Stop hook (`asyncRewake`) として待機します。確認のたびに、タスクの出力の末尾 (子エージェントは会話記録の直近の操作と本文) を判定役の Haiku へ渡します。判定役は前回の確認時と比べて、進んでいる・止まっている・判断できないのいずれかを返します。進んでいる間はエージェントを起こさないため、エージェントのトークンを使いません。止まっている・判断できない場合は、判定理由と出力の末尾を添えてエージェントを起こします。そして、タスクを止めて原因を調べ、直すか別の方法でやり直すようエージェントに指示します。判定役の呼出しに失敗した場合も、止まったタスクを見逃さないよう、判断できないものとして起こします。タスクが終われば Claude Code 自身がエージェントを起こし、次のターン終了で数え直します。出力をすべてファイルへ向けたコマンドは判定役から進み具合が見えず、確認のたびに起こすことになるため、進み具合を標準出力にも出してください。

前面で動くコマンドの間は、エージェントもこの監視も動けません。Claude Code は上限を過ぎた前面のコマンドをバックグラウンドへ移すため、移った後はこの監視の対象になります。前面で監視されずに待つ時間を短く保つため、`claude/settings.json` で上限の最大値 (`BASH_MAX_TIMEOUT_MS`) を既定の上限と同じ 5 分にしています。

Codex は待機中のエージェントを起こせないため、`task-monitor.sh` が実行中の子エージェントとバックグラウンドのコマンドを記録し、残っている間はターンの終了を止めます。Linux と macOS では、hook がターン終了時にコマンドの呼び出し ID を実行中のプロセスと照合します。起動を拒否されたコマンドや終了済みのコマンドは待機対象から外します。OS がプロセスの環境変数を隠す場合や、ほかの OS でプロセスを照合できない場合、hook は Codex の終了記録を確認します。状態が分からない呼び出しが残れば、hook はエージェントに元のツールの返答を一度だけ確認させます。エージェントは返答にある実行中のセッション ID で結果を回収します。止めるときは、`wait_agent` または空の `write_stdin` で予定の時間だけ待ってから最新の内容を確かめるよう指示します。`wait_agent` の待ち時間は hook が予定の値へ書き換え、戻るたびに子の rollout の直近の操作と本文を渡します。進んでいるかはエージェント自身が判断します。停滞と意図した待機の見分け方は、Claude Code の判定役に渡す基準と共通です。待ち時間は、利用者の入力・子の起動や再依頼・新しいバックグラウンドのコマンドで 10 分から数え直します。エージェントがツールを一度も呼ばないままターンを終えることが 3 回続いたら、止めるのをやめ、残っているタスクを報告させます。空の `write_stdin` で 40 分待てるよう、`codex/config.toml` の `background_terminal_max_timeout` を 40 分にしています。Codex の Stop hook は `task-monitor.sh codex stop` を直接呼び出します。Codex の `/hooks` でこの登録を信頼すると、未回収の処理や kata に登録した未検証の変更がある間はターンの終了を保留します。既存の起動時 hook の信頼設定を引き継ぐため、取り除いた起動時の登録位置には空のグループを置いています。

Codex は `CODEX_HOME` 配下の `sessions` から子の記録を読みます。未設定なら `~/.codex/sessions` を使います。

## 共通フックへの切り替え

旧フックを読み込んだセッションでは、バックグラウンド作業を完了させてから更新してください。更新後は両 CLI で新しいセッションを開始します。Codex では `/hooks` で変更されたコマンドを確認して信頼し直してください。承認前は記憶検索や監視が動かない場合があります。

Windows では Git for Windows を使います。`bash` だけを指定すると WSL が起動する環境があるため、`git --exec-path` から Git に付属する `bin/bash.exe` を探します。Claude Code にはセットアップ時に `CLAUDE_CODE_GIT_BASH_PATH` で実行ファイルを指定します。Codex の `commandWindows` は `~/.agent-shared/bin/git-bash.ps1` を介して他の OS と同じスクリプトを呼びます。`codex/hooks.json` の変更後は Codex の `/hooks` で対象のコマンドを確認し、信頼し直してください。

Bash 実行前の `pre-tool-use.sh` は、macOS の Claude Code ではサンドボックス内の `gh` がキーチェーンを読めない場合に備えて警告します。Codex では監視用にコマンドの開始を記録します。
