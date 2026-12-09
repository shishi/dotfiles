# エージェントの設定

Claude Code・Codex・Antigravity CLI は [共通指示](../codex/AGENTS.md) と作業別の skill を使います。`setup.sh` は設定と共有ツールへのリンクを作成します。

```sh
bash setup.sh
```

リンク先が異なる既存のエージェント用ディレクトリは `.back` に退避します。マウントされた `~/.claude` は保持します。fish・nvim・helix・Emacs・wezterm・ghostty をリンクする場合、既存の実設定ディレクトリは削除します。ghostty のリンクは macOS と Linux が対象です。

## 構成

| 用途 | 場所 |
|---|---|
| 共通の指示 | `codex/AGENTS.md` |
| Claude Code の共通指示の読み込み | `claude/CLAUDE.md` |
| 実行前ガードとイベント処理 | `agent-shared/hooks/` |
| 操作の判定ルールの元ファイルと生成 | `agent-shared/policy/action-policy.json`、`agent-shared/bin/apply-action-policy` |
| 作業別の手順 | `claude/skills/`、`codex/skills/` |
| 外部から取り込んだ skill・ファイル・節を表示 | `python3 agent-shared/bin/skill-sources.py` |
| モデル間の委譲 | [agent-delegation](../codex/skills/agent-delegation/SKILL.md) |
| 独立レビュー | [review-gate](../codex/skills/review-gate/SKILL.md)、[codex-review](../claude/skills/codex-review/SKILL.md)、[cross-cli-review](../codex/skills/cross-cli-review/SKILL.md) |

## Antigravity CLI

`setup.sh` は `~/.gemini/config/` の `AGENTS.md`・`GEMINI.md`・`skills.json`・`hooks.json` と `plugins/pstack` を個別にリンクします。既存のファイルは同じ場所の `.back`、既存の pstack はプラグインの検索対象外にある `~/.gemini/config/pstack.back` に退避します。退避先があれば番号を付けます。他のプラグインはそのまま使えます。読み込む共有 skill と除外する項目は [skills.json](../antigravity/skills.json) で指定します。

CLI は `~/.gemini/antigravity-cli/settings.json` から[共通設定](../antigravity/settings.json)を読みます。`setup.sh` は既存の拒否・許可ルール、モデル、信頼済みの作業場所を稼働設定に引き継ぎます。元のファイルを `.back` に退避してからリンクします。`brain/` などの履歴は端末に残ります。共通設定では `auto` モードと権限プリセット `always-proceed` を使い、ターミナルの sandbox を切ります。個別の確認・拒否ルールに該当しなければ、CLI はターミナルコマンド・Web リクエスト・MCP ツールを確認なしで実行します。個別のルールはプリセットより優先されます。共通設定では `git status` を許可します。`sudo` などの高リスクな操作は、静的な拒否ルールではなく下の `agy-safety-hook` が判定します。以前の共通設定にあった `sudo` の拒否ルールは、`setup.sh` が稼働設定から取り除きます。[権限規則](https://antigravity.google/docs/cli-permissions)

sandbox で記憶リポジトリへの書き込みを許可するには、`write_file` に絶対パスが必要です。`setup.sh` は origin の取得先とすべての push 先が承認済みの記憶リポジトリに一致した場合に、Claude Code・Codex・共有の記憶リンクを更新します。`~/.agent-shared/memory` がそのリポジトリを指すと、リンク先の実パスを端末の許可リストに加えます。再実行時に取り消すのは、以前のセットアップが追加した許可だけです。[Antigravity CLI の sandbox 仕様](https://antigravity.google/docs/sandbox/?tab=cli)

Git の clean フィルターは実行モード・権限プリセット・sandbox の設定と、共通の許可・拒否ルールを取り込みます。共通ルールを追加するときは、設定と[フィルター](../agent-shared/bin/antigravity-settings-filter.py)の `PUBLIC_RULES` を一緒に更新します。追加したルール、信頼済みの作業場所、モデルやアカウントなどの端末設定は Git の管理外です。フィルターは稼働中の設定を `${XDG_STATE_HOME:-$HOME/.local/state}/antigravity-settings/` に控えます。checkout 時は smudge フィルターが共通設定に端末設定を戻します。

Antigravity は共通指示と [固有の指示](../antigravity/GEMINI.md) を読み、要件整理・短い直接確認・委譲の組み立て・成果とテストの照合・利用者との対話を担当します。コード・設定・文書・テストの作成や編集と、別担当に渡す調査・確認・受入・検証は Codex (Astra / xhigh) または Claude Code (Opus / medium) に委譲します。pstack の読み取り調査やパネル役と `user-acceptance` の受入担当も同じモデルを使います。[委譲の手順](../codex/skills/agent-delegation/SKILL.md)

並列作業では Herdr Core の複数の子端末か複数のコマンドで委譲先の CLI を起動します。組み込みの `invoke_subagent`・`define_subagent`・`run_workflow`・`swarm` は利用者が明示したときだけ使います。別 CLI に同等の機能がない画像生成 (`image-generator`) だけは例外です。両 CLI が使えない場合は委譲対象の作業を保留し、理由・試した経路・残件を利用者に報告して判断を待ちます。Antigravity が直接編集するのは利用者が明示した場合だけです。

`empirical-prompt-tuning` は挙動を測る対象に指定された CLI とモデルを使います。[review-gate](../codex/skills/review-gate/SKILL.md) の初回は Claude CLI (Opus / high) と Codex CLI (Astra / xhigh) に spec-scope・correctness の両観点を依頼します。片系統の許容候補が尽きた場合は、[復旧手順](../codex/skills/review-gate/references/recovery.md)に従って他方の CLI が全観点を独立に確認すれば通過できます。両 CLI とも使えないか、個別依頼で必須の系統を欠く場合は自己代替せず未通過とします。Antigravity はレビュー担当とその代替先から外します。

[hooks.json](../antigravity/hooks.json) は Bash ラッパーを呼び出し、Python 3 で共有 hook の出力を Antigravity 用の JSON に変換します。起動時には共有の記憶と、Herdr Core の端末内なら操作案内を渡します。共有パスに `.git` がなければ `resolve-memory-dir.sh` が返す場所を使います。同じ文面でも次のターンには再検索します。入力時の記憶検索が失敗すると、Antigravity はエラーを表示してモデルの呼び出しを止めます。

`run_command` で Git や GitHub に書き込むと、`PostToolUse` で共有 hook が確認した結果を会話ごとに保存します。PR や issue の URL はツールの実行結果からも取得します。編集・コメント対象の URL が分からなければ、作業ディレクトリと指定先を使って `gh` に問い合わせます。ツール終了時には空の JSON を返し、`PostInvocation` で保存した通知を一度だけ渡します。

`run_command`・`write_file`・`edit_file` の前には、`PreToolUse` で `agy-safety-hook` が操作を判定します。普段の操作は許可し、高リスクな操作は判定役のモデルに回します。判定役を待つ上限は 75 秒なので、hook の `timeout` は 90 秒にしています。コマンドが PATH に無い端末では許可を返し、操作を止めません。コマンドと設定は Home Manager などの環境管理側から配ります。

## 操作の判定ルール

Claude Code は auto mode の組み込みルール、Codex は Auto-review の組み込みポリシーで判定します。独自ポリシーは `agent-shared/policy/action-policy.json` の `enabled` を `false` にして一時停止しています。

停止中は Codex の起動フックが設定を更新せず、Claude Code の `PermissionRequest` フックは利用者の代わりに許可・拒否を返しません。Claude Code が確認を必要と判断したときは、利用者に通常の確認画面を出します。以前に生成した上書きが残っている場合は、Python 3.11 以降で `python3 agent-shared/bin/apply-action-policy` を実行すると、Claude Code の `autoMode` と Codex の `[auto_review].policy` を取り除きます。`--check` で設定との差分を確認できます。

### 独自ポリシーを再開する

`enabled` を `true` にして `python3 agent-shared/bin/apply-action-policy` を実行します。Claude Code の `autoMode` が生成され、同じルールを参照する `PermissionRequest` フックが利用者に代わって確認に答えます。Codex にも独自ルールを適用する場合は、生成前に `codex_custom_policy` も `true` にします。`[auto_review].policy` は組み込みポリシー全体を置き換えるため、生成時に `codex debug models` からその時点の組み込みポリシーを取得して独自ルールを足します。起動フックが更新したポリシーは、Codex が次のセッションで読み込みます。

独自ルールは `action-policy.json` の `rules` に定義します。片方の CLI にだけ渡す規則は `targets` で指定します。依頼のない push を止める独自ルールは、`disabled` を付けて戻し方と一緒に残しています。

独自ルールは、エージェント自身が作業を続けられなくなる操作を止めます。ほかのセッションの未コミット変更を捨てる操作と、dotfiles が配備する skill フォルダーへ `managed-skills.sh` を通さずに skill を入れる操作も止めます。記憶リポジトリや利用者自身のリポジトリへの通常の push、Claude Code と Codex への委譲・レビュー、同じ会話で承認済みの操作の繰り返しは許可します。Antigravity への一般作業の委譲は、利用者が委譲先を明示した場合に許可します。削除、履歴の書き換え、公開先への公開には承認を持ち越しません。通常の push を許可する宛先に組織や他人のリポジトリは含まれず、force push や push する内容は引き続き審査します。

Claude Code の `allow` は、組み込みルールを `$defaults` で取り込みます。組み込みの `allow` は `soft_deny` に足した規則より優先されるため、組み込みの `allow` を外す場合は `drop_default_allow` にそのラベルを書きます。その場合は組み込みの一覧から該当するルールを除いた全文を生成します。`classifyAllShell` で、シェルコマンドが `permissions.allow` に一致したときも auto mode の分類器を通します。

`PermissionRequest` フックは、auto mode でも組み込みの検査が確認画面を出すときに動きます。判定役の `claude -p` は、分類器の実効ルール・利用者の発言・過去のツール呼び出し・確認待ちの操作から許可か拒否を返します。判定に失敗した場合は操作を拒否します。利用者への質問と計画の承認は通常どおり表示します。

同梱ポリシーのライセンスは [Apache License 2.0](../agent-shared/policy/codex-policy.LICENSE) です。

外部への書き込み後は `outward-write-readback.sh` が対応する内容の取得結果を通知します。

## commit 時の検査

`setup.sh` は、この checkout の通常の `git commit` に検査を登録します。pre-commit は可搬性・master 以外のブランチでの commit・競合マーカー・gitleaks による秘密情報を検査します。既存ファイルの改行コードの切り替えと、CRLF の新しいファイル (HEAD にある最も近い祖先のディレクトリの下に同じ拡張子の CRLF ファイルがあれば認める。ルート直下は認めない) も止めます。`claude/` と `codex/` の skill と reviewer 定義の同期、skill と `claude/agents` の形 (`tests/skill-lint.py`)、操作の判定ルールの生成物とのずれも検査します。同期と生成物は stage した内容の写しで検査するので、別セッションの未コミット変更では止まりません。hook は `git rev-parse --git-path hooks` の示すディレクトリ (既定は `.git/hooks`) へ写した版が動きます。`agent-shared/git-hooks/` を変えたら `bash agent-shared/bin/install-dotfiles-hooks.sh` を再実行します。

エージェント (Claude Code・Codex・Antigravity) の commit は、どの repo でも個人の git 設定の hook が検査します。`.gitconfig.*` の `hook.agent-commit-msg` は、件名を Conventional Commit の形式と 50 字未満で検査します。`hook.agent-pre-commit` は、stage した Markdown の追加した行を writing-prose の日本語の表記で検査します。Cargo の repo に新しく追加した mod.rs と、ADR の置き換えで互いのリンクが無いことも止めます。Claude Code は `CLAUDECODE`、Codex は `CODEX_THREAD_ID` で判定します。Antigravity は `ANTIGRAVITY_AGENT` か `ANTIGRAVITY_CONVERSATION_ID` のどちらかに値があれば対象です。どの変数も空なら、人手の commit としてこれらの検査を省きます。エージェントの `!` によるシェル実行やエージェントが起動した端末はこの環境変数を引き継ぐので、そこでの commit も検査されます。個人記憶の repo と、merge・cherry-pick・revert の途中の commit は検査しません。設定による hook は Git 2.54 以降で動き、それより前の Git では検査されません。
既存の `core.hooksPath` を尊重します。既存の pre-commit hook があれば保存し、検査に成功した後に呼び出します。
共有の hooks ディレクトリを使う他のリポジトリでは、検査を有効にしません。

検査対象は作業ツリーではなく stage 済みの内容です。追加・変更した symlink はリポジトリ内の
追跡対象を相対パスで参照する必要があります。Claude Code・Codex・Antigravity の hook 設定に追加したコマンドの
直接の引数にも、`/dev/null` 以外の絶対パスを書けません。実行時のホームディレクトリや PATH から解決します。
Hunk の手順も、固定した配布先への symlink ではなく、実行版の `hunk skill show` から取得します。

拒否時は対象ファイルを表示します。エージェントが修正して stage し直し、同じ commit を再実行します。
この検査はコマンドの直接の引数と symlink の参照を扱います。入れ子のスクリプトの本文や、実行時に
組み立てる値は解析しません。生成処理による作業ツリーへの書き込みを
止めるものではなく、変更の目的・既存機能との整合性は引き続き独立レビューで確かめます。

## skill の由来と編集先

外部から取り込んだ範囲と出典は、repo のルートで次のコマンドを実行すると、配備先ごとに確認できます。

```sh
python3 agent-shared/bin/skill-sources.py
```

自作 skill を追加するだけなら登録作業はありません。初めて扱う skill は配備先の実ファイル、Git の履歴・初版、必要なら前身を調べます。表に記載がないだけで自作と判断せず、自作と確認できた箇所を編集します。由来が確定しない箇所は読み取りに留めます。

- [自動取得の manifest](../agent-shared/managed-skills.tsv) にある skill は [managed-skills](../codex/skills/managed-skills/SKILL.md) で更新します。`fork` すると、選んだ CLI の `skills/<名前>.skill-source` に配布元と取り込み範囲が自動で残ります。
- 個別に外部の本文・補助ファイル・節を取り込む場合は、その出典が分かる時点で、同じ配備先の `<名前>.skill-source` に一度記録します。ファイルは skill ディレクトリの隣に置きます。1 行に「skill 内の相対パス（全体は `./`）・取り込んだ範囲・出典 URL」をタブ区切りで書きます。片側にだけ配備するものはその側だけに置きます。skill 名や対象ファイルを移すときは出典も移し、範囲を外すときは対応する宣言を消します。
- 整理中は、記録された外部の部分を比較に使います。翻案版の更新を頼まれた場合は、上流の差分を確認して Git 管理中のローカル版に必要な変更を取り込みます。配布物の写しは更新時に差し替えます。
- Herdr の生成元は各 CLI の手引きで、この repo が加える説明は [overlay](../agent-shared/skill-overlays) にあります。Hunk のように CLI から手引きを読む入口では、入口と CLI が返す本文の由来を分けます。

出典表は直接編集しません。ローカルの表は次の時点で更新されます。同じ内容なら書き直しません。

- セットアップと fork の完了時
- 出典の変更や skill ファイルの増減・移動を含む commit の直前
- checkout・merge の後

checkout・merge ではセットアップ時に Git の管理領域に配置した生成器を使います。保存先は `git rev-parse --git-path skill-sources.tsv` で確認できます。表は Git のステージに追加されません。冒頭のコマンドでは commit 前の手元の変更もすぐに確認できます。設定から複数の hook を登録できない旧版の Git で既存の post-checkout または post-merge がある場合、インストーラーはその hook を保持し、追加できなかったイベント名を表示します。

配布元の著作権表示と過去の出典は `claude/skills/*.LICENSE` と[追加の出典・ライセンス表示](../agent-shared/skill-sources.NOTICE)にあります。plugin と Codex の system skill の修復は [skill-source-overrides](../codex/skills/skill-source-overrides/SKILL.md) に従います。

## 外部 skill

導入・同期・削除・fork の手順は [managed-skills](../codex/skills/managed-skills/SKILL.md) にあります。

### Herdr の skill

Herdr Core の端末で作業すると、エージェントは独立して進められる仕事を子端末に割り当て、親から進捗を確認して結果を回収します。作業や成果を画面に表示する依頼には Herdr App を使います。委譲の判断は [agent-delegation](../codex/skills/agent-delegation/SKILL.md)、端末と画面の手順は生成された各 skill にあります。

herdr-core と herdr-app の skill は、各 CLI が `--skill` で出力する手引きを本文にして、`setup.sh` が生成します。手引きは端末に入っている CLI の版で変わるため、生成した SKILL.md は Git で管理しません。いつ使うかを決める description と、この repo の補足は `agent-shared/skill-overlays/<skill 名>.md` に書き、手引きの前に置きます。上流の手引きを取り込み直しても、この上書きは毎回重なります。CLI を更新したら、次のコマンドで手引きを取り込みます。

```sh
bash ~/.agent-shared/bin/herdr-skills.sh sync
```

CLI が入っていない端末では何もしません。手引きを取得できなかったときは、既存の skill を残して失敗を報告します。生成した skill は Git に含まれません。そのため、clone した直後の端末やこの仕組みを取り込んだ直後の端末では、`setup.sh` か上のコマンドを実行するまで herdr-core と herdr-app の skill がありません。

旧 Herdr (`herdr` CLI のターミナル) の中でエージェントを動かすと、`herdr integration install` が入れる hook がセッションの状態を Herdr へ送り、`herdr` skill が操作の手順を示します。hook は旧 Herdr のペインを示す `HERDR_SOCKET_PATH` と `HERDR_PANE_ID` が無ければ何もせず正常終了するので、herdr の入っていない端末でも登録はそのままで動きます。Herdr Core の端末は Codex のクリップボード転送のために `HERDR_ENV=1` を立てるため、`herdr` skill の確認はそこでも通ってしまいます。Herdr Core の端末では `herdr-skill-nudge.sh` が、`herdr` skill を使わないよう案内します。

インストーラーはこの repo の `claude/` と `codex/` へ直接書き込むため、書き込まれたファイルを Git で管理しています。`herdr` の SKILL.md と `herdr-agent-state.sh` はインストーラーの出力のままにし、編集しません。インストーラーを再実行して差分が出たら、herdr の登録以外の変更を戻してから取り込みます。

- hook の登録は、ホームディレクトリからの書き方 (`~/.claude/hooks/herdr-agent-state.sh`・`~/.codex/herdr-agent-state.sh`) に直します。インストーラーは絶対パスを書きます。
- `codex/hooks.json` では、インストーラーが消す空のグループを元の位置に戻し、herdr の組を SessionStart の末尾に置いて `commandWindows` を付けます。下の監視の節にあるとおり、Codex は hook の信頼を登録の位置で覚えるため、位置がずれると既存の hook を信頼し直す必要が出ます。
- インストーラーが hunk-review の SKILL.md を配布先への symlink に置き換えたら、Git の版に戻します。

## MCP サーバー

Antigravity の非公開の接続先と認証情報は、端末ローカルの `~/.gemini/config/mcp_config.json` に置きます。`setup.sh` の再実行後もこのファイルを使えます。dotfiles で管理するのは公開できる MCP サーバーだけです。必要に応じて plugin の `mcp_config.json` で配布します。

Claude Code の MCP サーバーは `claude/skills/private-mcp/` のローカル plugin で宣言します。`claude/skills/<plugin 名>/.claude-plugin/plugin.json` があるディレクトリは、Claude Code が `<plugin 名>@skills-dir` として自動で読み込むため、marketplace の登録も `claude/settings.json` への追加も要りません。`claude plugin marketplace add` は使いません。このコマンドは端末ごとの絶対パスを `claude/settings.json` に書き込み、公開 repo に残します。

サーバーを足すときは、`claude/skills/private-mcp/.mcp.json` の `mcpServers` に 1 つ追加します。接続先を公開できない場合は、`plugin.json` の `userConfig` にキーを 1 つ足し、`sensitive: true` を付けます。この指定を外すと、Claude Code は値を `claude/settings.json` の `pluginConfigs` に書き込みます。このファイルは公開 repo の実ファイルです。

接続先の値は端末ごとに 1 回入れます。

```sh
echo '{"slate_url":"<URL>"}' | claude plugin configure private-mcp@skills-dir --values-stdin
```

`sensitive` を付けたキーの値は `~/.claude/.credentials.json` に入るため、Git の管理外です。宣言と値の反映には、Claude Code の再起動か `/reload-plugins` が要ります。

この plugin は skill ではなく外部から取り込んだものでもないため、`.skill-source` による出典の記録は要りません。Codex は別の仕組みで MCP サーバーを設定するので、この plugin を読み込むのは Claude Code だけです。

## 記憶

個人の記憶は非公開リポジトリで管理し、3 つの CLI が `~/.agent-shared/memory` から参照・保存します。従来の `~/.claude/memory` と `~/.codex/memory` も同じ clone を指します。セッション開始時に同期を試み、記憶と索引を渡します。索引が起動時の出力上限に収まらなければ、入力時に渡します。入力時には検索候補を渡し、索引が更新されていればその版を渡します。本文は索引から選んで取得します。

```sh
bash ~/.agent-shared/hooks/inject-memory.sh ~/.agent-shared/memory lookup '検索語'
```

同期できない場合はローカルの確定済み記憶を使います。

現在の方針は、同じ Markdown の中で適用範囲とキーを持つ決定として保存します。たとえば `~/.agent-shared/bin/memory-decision get KEY --scope project:SLUG` は、そのプロジェクトで使う値を返します。個別の値がなければ全体の値を使います。経験は、当時の条件と結果を含む文章として残ります。各 CLI は、会話に届く共通の索引から必要な事例を選び、本文を読んで判断します。

プロジェクトは Git の `origin` から識別します。SSH と HTTPS で同じ接続先を指定した clone は同じ記憶を読みます。GitHub では所有者名とリポジトリ名の大文字・小文字が違う表記も同じ記憶を読みます。

`origin` から識別できないリポジトリでは、各端末で `git config --local agentMemory.projectId <ID>` に同じ値を設定します。英数字・ピリオド・ハイフン・アンダースコアからなる単独の ID で、接続先を持たないリポジトリを識別できます。既存の接続先と同じ記憶を選ぶには、記憶の `repository` と同じ `ホスト名/所有者/リポジトリ名` を指定します。この値は記憶の選択にだけ使います。

旧形式のプロジェクト記憶を移行するときは、既存のファイルの frontmatter に、認証情報を除いた `repository: ホスト名/所有者/リポジトリ名` を設定します。単独の ID を使う場合は `repository: local:<ID>`、特定の作業ディレクトリに限る場合は `repository: directory:<絶対パス>` を設定します。移行が揃った版に `projects/.repository-routing-v1` を置くと、接続先や適用範囲を確認できない旧形式のファイルを自動選択の対象から外します。

## 作業ワークフロー

Claude Code・Codex・Antigravity は pstack の `poteto-mode` を開いて依頼に合うプレイブックを選びます。利用者から直接指定する場合は Claude Code の `/pstack:poteto-mode` と Codex の `$pstack:poteto-mode` が入口です。

- Claude Code は上流が公開する `pstack@cursor-plugins` を使います。`settings.json` で marketplace とプラグインを宣言すると、Claude Code が起動後にバックグラウンドで取得します。中身は上流が `pstack/` から生成した Claude Code 用のツリーで、Cursor の名前は上流の [Claude Code 用の読み替え表](../agent-shared/pstack/docs/harness/claude-code.md) で読み替えます。
- Codex は `pstack@pstack-codex` を使います。上流に Codex 用のツリーは無いため、[取り込み元](../agent-shared/pstack/UPSTREAM) に記した上流コミットの `agent-shared/pstack` から、上流の生成スクリプトと同じ規則で `agent-shared/pstack-codex/marketplace` を生成します。本文は変えず、Cursor の名前を使う SKILL.md に [Codex 用の読み替え表](../agent-shared/pstack-codex/codex.md) を読む一行を足します。上流で手動起動に限る skill は `agents/openai.yaml` で暗黙の呼び出しを止め、`poteto-agent` と `comment-sicko` は `codex/agents/` に役割として置きます。
- Antigravity は `~/.gemini/config/plugins/pstack/skills/poteto-mode/SKILL.md` を開きます。Codex と同じ上流コミットからネイティブプラグインを生成し、[Antigravity 用の読み替え表](../agent-shared/pstack-antigravity/antigravity.md) でツール・担当・パスを対応づけます。
- `deslop` は上流の `cursor-team-kit` にあり、Claude Code と Codex に managed skill として入れ、Antigravity も共有 skill として読み込みます。

上流を更新するときは、`agent-shared/pstack` を新しいコミットで置き換えて `UPSTREAM` を書き換えます。`node agent-shared/bin/pstack-codex.mjs` と `node agent-shared/bin/pstack-antigravity.mjs` で両版を生成し直します。生成で読み替え表に無い名前が見つかったら、Codex は読み替え表、Antigravity は[対応行の定義](../agent-shared/pstack-antigravity/adapter.json)に追記して再生成します。`bash tests/pstack-codex.sh` と `bash tests/pstack-antigravity.sh` で生成物が上流と表に一致することを確かめます。Codex は `bash agent-shared/bin/pstack-codex-install.sh` で入れ直し、Antigravity はリンク先の生成物を読みます。Claude Code は `claude plugin marketplace update cursor-plugins` と `claude plugin update pstack@cursor-plugins` で同じ版へ上げます。

pstack の手順には上流の本文を使います。「レビューして」と頼むと、どちらの CLI も `review-gate` を使います。自作 skill に取り入れた Superpowers の手順やスクリプトを更新するときは、出典表にある取り込み範囲を上流と照合します。

切替前のスキル・フック・設定はコミット `e4b0c669cd206362acece88518612a59db34f8ed` から取り出せます。ローカルの退避タグは `kata-before-poteto-e4b0c66` です。復元する場合は、隔離したクローンで切替コミットの逆差分を確認し、その後の変更と重なる箇所を調整してから反映します。Codex は復元後に `/hooks` で状態を確認してください。既存の作業メモは元の場所にあります。切替前の hook 登録を保持したセッション向けには、無処理の入口と Codex の監視だけを中継する入口を残します。新しいセッションは新しい入口から始めてください。

## コンテキストの圧縮

圧縮の要約に残す内容は、Claude Code では `claude/CLAUDE.md` の「Compact Instructions」で指定します (採用・却下した案と理由・現在の段階・承認範囲・任せた作業の状態)。Codex は OpenAI のサーバー側で圧縮するため、`compact_prompt` は使われず、要約の中身を指定できません。

圧縮の直後には、両エージェントで `agent-shared/hooks/compaction-recovery.sh` が SessionStart hook (matcher `compact`) として動きます。追加のコンテキストとして、次の 3 点を渡します。

- 要約を次の行動の指示として扱わないこと
- 計画とルールを正とすること
- 圧縮だけを理由に承認を求め直さないこと

引数 `claude` / `codex` で、現在の作業を確かめる手段 (TaskList / 計画) を切り替えます。

## skill を開かせる注記

Claude Code では、`agent-shared/hooks/skill-check-note.sh` が UserPromptSubmit hook として動き、毎回の入力に短い注記を添えます。注記は、使える skill の一覧と共通指示の呼出条件を入力と照合するよう求めます。照合は回答や作業を始める前に行い、該当する skill を開きます。判定の一覧は応答に書かないよう求めます。設定を読む `claude -p` (`--setting-sources` を指定しない呼び出し) にも同じ注記が届きます。

長い会話や圧縮の後では、訂正を受けたときの create-rule や push の前の secrets-scan のように、共通指示が求める skill をエージェントがほとんど開かないまま答えます。この注記を添えると開く回は増えますが、開かない回のほうがまだ多いので、skill が必ず読まれる仕組みではありません。「該当する skill があれば開く」と添えるだけの短い注記では、開く回はわずかしか増えず、採用の基準に届きませんでした。注記の文面を変えるときは測り直してください。測るには、skill を開くべき利用者の発言を含む長い会話の記録を、その発言の直前で切って複製します。複製を `claude -p --resume` で再開してその発言を入れ、該当する skill を開いてから答えたかを注記の有無で比べます。注記なしの条件は、`SKILL_CHECK_NOTE=off` を付けて `claude -p` を起動して作り、設定ファイルは変えません。手順は [empirical-prompt-tuning](../claude/skills/empirical-prompt-tuning/SKILL.md) に従います。

注記は入力の文言を見ません。文言の照合でエージェントの行動を決める方式は使わないためです。Codex では効果を測っていないので、登録していません。

## バックグラウンド処理の確認

監視 hook は、エージェントがバックグラウンドのタスク (シェルのコマンド・子エージェント) を起動したまま、結果を待つだけになる状態を防ぎます。確認は、ターンの終了から 10 分後・その 20 分後・その 40 分後と、以後 40 分ごとに行います。間隔を 60 分以下に保つのは、Codex で待機から戻ったエージェントが 1 時間のプロンプトキャッシュを使えるようにするためです。Claude Code では進んでいる間はエージェントを起こさないため、2 回目以降の確認で起こした場合はキャッシュが切れていることがあります。

Claude Code では `task-monitor-claude.sh` が Stop hook (`asyncRewake`) として待機します。確認のたびに、タスクの出力の末尾 (子エージェントは会話記録の直近の操作と本文) を判定役の Haiku へ渡します。判定役は前回の確認時と比べて、進んでいる・止まっている・判断できないのいずれかを返します。進んでいる間はエージェントを起こさないため、エージェントのトークンを使いません。止まっている・判断できない場合は、判定理由と出力の末尾を添えてエージェントを起こします。そして、タスクを止めて原因を調べ、直すか別の方法でやり直すようエージェントに指示します。判定役の呼出しに失敗した場合も、止まったタスクを見逃さないよう、判断できないものとして起こします。タスクが終われば Claude Code 自身がエージェントを起こし、次のターン終了で数え直します。出力をすべてファイルへ向けたコマンドは判定役から進み具合が見えず、確認のたびに起こすことになるため、進み具合を標準出力にも出してください。

前面で動くコマンドの間は、エージェントもこの監視も動けません。Claude Code は上限を過ぎた前面のコマンドをバックグラウンドへ移すため、移った後はこの監視の対象になります。前面で監視されずに待つ時間を短く保つため、`claude/settings.json` で上限の最大値 (`BASH_MAX_TIMEOUT_MS`) を既定の上限と同じ 5 分にしています。

Codex は待機中のエージェントを起こせないため、`task-monitor-codex.sh` が実行中の子エージェントとバックグラウンドのコマンドを記録し、残っている間はターンの終了を止めます。Linux と macOS では、hook がターン終了時にコマンドの呼び出し ID を実行中のプロセスと照合します。起動を拒否されたコマンドや終了済みのコマンドは待機対象から外します。OS がプロセスの環境変数を隠す場合や、ほかの OS でプロセスを照合できない場合、hook は Codex の終了記録を確認します。状態が分からない呼び出しが残れば、hook はエージェントに元のツールの返答を一度だけ確認させます。エージェントは返答にある実行中のセッション ID で結果を回収します。止めるときは、`wait_agent` または空の `write_stdin` で予定の時間だけ待ってから最新の内容を確かめるよう指示します。`wait_agent` の待ち時間は hook が予定の値へ書き換え、戻るたびに子の rollout の直近の操作と本文を渡します。進んでいるかはエージェント自身が判断します。停滞と意図した待機の見分け方は、Claude Code の判定役に渡す基準と共通です。待ち時間は、利用者の入力・子の起動や再依頼・新しいバックグラウンドのコマンドで 10 分から数え直します。エージェントがツールを一度も呼ばないままターンを終えることが 3 回続いたら、止めるのをやめ、残っているタスクを報告させます。空の `write_stdin` で 40 分待てるよう、`codex/config.toml` の `background_terminal_max_timeout` を 40 分にしています。Codex の Stop hook は `task-monitor-codex.sh stop` を直接呼び出します。Codex の `/hooks` でこの登録を信頼すると、未回収の処理がある間だけターンの終了を止めます。既存の起動時 hook の信頼設定を引き継ぐため、取り除いた起動時の登録位置には空のグループを置いています。

Codex の hook を変更した場合は `/hooks` で信頼し直してください。
