# エージェントの設定

Claude Code と Codex の設定、hook、操作の判定ルールを管理します。共通の指示文と skill は置いていません (理由は[指示文と skill を置かない理由](#指示文と-skill-を置かない理由))。`setup.sh` は設定と共有ツールへのリンクを作成します。

```sh
bash setup.sh
```

リンク先が異なる既存のエージェント用ディレクトリは `.back` に退避します。マウントされた `~/.claude` は保持します。fish、nvim、helix、Emacs、wezterm、ghostty をリンクする場合、既存の実設定ディレクトリは削除します。ghostty のリンクは macOS と Linux が対象です。

## 構成

| 用途 | 場所 |
|---|---|
| 実行前ガードとイベント処理 | `agent-shared/hooks/` |
| commit 時の検査 | `agent-shared/git-hooks/pre-commit` |
| 以前の hook 登録を持つセッション向けの、何もしない入口 | `agent-shared/hooks/kata-*.sh`、`agent-shared/hooks/herdr-skill-nudge.sh` |
| 操作の判定ルールの元ファイルと生成 | `agent-shared/policy/action-policy.json`、`agent-shared/bin/apply-action-policy` |

## 操作の判定ルール

Claude Code は auto mode の組み込みルール、Codex は Auto-review の組み込みポリシーで判定します。独自ポリシーは `agent-shared/policy/action-policy.json` の `enabled` を `false` にして一時停止しています。

停止中は Codex の起動フックが設定を更新せず、Claude Code の `PermissionRequest` フックは利用者の代わりに許可・拒否を返しません。Claude Code が確認を必要と判断したときは、利用者に通常の確認画面を出します。以前に生成した上書きが残っている場合は、Python 3.11 以降で `python3 agent-shared/bin/apply-action-policy` を実行すると、Claude Code の `autoMode` と Codex の `[auto_review].policy` を取り除きます。`--check` で設定との差分を確認できます。

### 独自ポリシーを再開する

`enabled` を `true` にして `python3 agent-shared/bin/apply-action-policy` を実行します。Claude Code の `autoMode` が生成され、同じルールを参照する `PermissionRequest` フックが利用者に代わって確認に答えます。Codex にも独自ルールを適用する場合は、生成前に `codex_custom_policy` も `true` にします。`[auto_review].policy` は組み込みポリシー全体を置き換えるため、生成時に `codex debug models` からその時点の組み込みポリシーを取得して独自ルールを足します。起動フックが更新したポリシーは、Codex が次のセッションで読み込みます。

独自ルールは `action-policy.json` の `rules` に定義します。片方の CLI にだけ渡す規則は `targets` で指定します。依頼のない push を止める独自ルールは、`disabled` を付けて戻し方と一緒に残しています。

独自ルールは、エージェント自身が作業を続けられなくなる操作を止めます。記憶リポジトリや利用者自身のリポジトリへの通常の push、Claude Code と Codex への委譲・レビュー、同じ会話で承認済みの操作の繰り返しは許可します。削除、履歴の書き換え、公開先への公開には承認を持ち越しません。通常の push を許可する宛先に組織や他人のリポジトリは含まれず、force push や push する内容は引き続き審査します。

Claude Code の `allow` は、組み込みルールを `$defaults` で取り込みます。組み込みの `allow` は `soft_deny` に足した規則より優先されるため、組み込みの `allow` を外す場合は `drop_default_allow` にそのラベルを書きます。その場合は組み込みの一覧から該当するルールを除いた全文を生成します。`classifyAllShell` で、シェルコマンドが `permissions.allow` に一致したときも auto mode の分類器を通します。

`PermissionRequest` フックは、auto mode でも組み込みの検査が確認画面を出すときに動きます。判定役の `claude -p` は、分類器の実効ルール、利用者の発言、過去のツール呼び出し、確認待ちの操作から許可か拒否を返します。判定に失敗した場合は操作を拒否します。利用者への質問と計画の承認は通常どおり表示します。

同梱ポリシーのライセンスは [Apache License 2.0](../agent-shared/policy/codex-policy.LICENSE) です。

外部への書き込み後は `outward-write-readback.sh` が対応する内容の取得結果を通知します。

## commit 時の検査

`setup.sh` は、この checkout の通常の `git commit` に検査を登録します。可搬性のほか、競合マーカー、gitleaks による秘密情報、既存ファイルの改行コードの切り替え、操作の判定ルールの生成物とのずれを検査します。hook は `.git/hooks` へ写した版が動くので、`agent-shared/git-hooks/` を変えたら `bash agent-shared/bin/install-dotfiles-hooks.sh` を再実行します。
既存の `core.hooksPath` を尊重し、既存の pre-commit hook があれば保存して、検査成功後に呼び出します。
共有の hooks ディレクトリを使う他のリポジトリでは、検査を有効にしません。

検査対象は作業ツリーではなく stage 済みの内容です。追加・変更した symlink はリポジトリ内の
追跡対象を相対パスで参照する必要があります。Claude・Codex の hook 設定に追加したコマンドの
直接の引数にも、`/dev/null` 以外の絶対パスを書けません。実行時のホームディレクトリや PATH から解決します。

拒否時は対象ファイルを表示します。エージェントが修正して stage し直し、同じ commit を再実行します。
この検査はコマンドの直接の引数と symlink の参照を扱います。入れ子のスクリプトの本文や、実行時に
組み立てる値は解析しません。生成処理による作業ツリーへの書き込みを
止めるものではなく、変更の目的・既存機能との整合性は引き続き独立レビューで確かめます。

## 旧 Herdr の連携 hook

旧 Herdr (`herdr` CLI のターミナル) の中でエージェントを動かすと、`herdr integration install` が入れる hook がセッションの状態を Herdr へ送ります。hook は旧 Herdr のペインを示す `HERDR_SOCKET_PATH` と `HERDR_PANE_ID` が無ければ何もせず正常終了するので、herdr の入っていない端末でも登録はそのままで動きます。

インストーラーはこの repo の `claude/` と `codex/` へ直接書き込むため、`herdr-agent-state.sh` を Git で管理しています。インストーラーの出力のまま編集せず、再実行して差分が出たら herdr の登録以外の変更を戻してから取り込みます。インストーラーが書く skill は Git で追跡しません。

- hook の登録は、ホームディレクトリからの書き方 (`~/.claude/hooks/herdr-agent-state.sh`・`~/.codex/herdr-agent-state.sh`) に直します。インストーラーは絶対パスを書きます。
- `codex/hooks.json` では、インストーラーが消す空のグループを元の位置に戻し、herdr の組を SessionStart の末尾に置いて `commandWindows` を付けます。下の監視の節にあるとおり、Codex は hook の信頼を登録の位置で覚えるため、位置がずれると既存の hook を信頼し直す必要が出ます。SessionStart の 2 番目と 3 番目の空のグループは、この位置を保つために残しています。

## 記憶

個人の記憶は非公開リポジトリで管理し、各エージェントの `memory/` から参照します。セッション開始時に同期を試み、記憶と索引を渡します。索引が起動時の出力上限に収まらなければ、入力時に渡します。入力時には検索候補を渡し、索引が更新されていればその版を渡します。本文は索引から選んで取得します。

```sh
bash ~/.agent-shared/hooks/inject-memory.sh ~/.codex/memory lookup '検索語'
```

Claude Code では `~/.claude/memory` を指定します。同期できない場合はローカルの確定済み記憶を使います。

現在の方針は、同じ Markdown の中で適用範囲とキーを持つ決定として保存します。たとえば `~/.agent-shared/bin/memory-decision get KEY --scope project:SLUG` は、そのプロジェクトで使う値を返します。個別の値がなければ全体の値を使います。経験は、当時の条件と結果を含む文章として残ります。Claude Code と Codex は、会話に届く共通の索引から必要な事例を選び、本文を読んで判断します。

プロジェクトは Git の `origin` から識別します。SSH と HTTPS で同じ接続先を指定した clone は同じ記憶を読みます。GitHub では所有者名とリポジトリ名の大文字・小文字が違う表記も同じ記憶を読みます。

`origin` から識別できないリポジトリでは、各端末で `git config --local agentMemory.projectId <ID>` に同じ値を設定します。英数字、ピリオド、ハイフン、アンダースコアからなる単独の ID で、接続先を持たないリポジトリを識別できます。既存の接続先と同じ記憶を選ぶには、記憶の `repository` と同じ `ホスト名/所有者/リポジトリ名` を指定します。この値は記憶の選択にだけ使います。

旧形式のプロジェクト記憶を移行するときは、既存のファイルの frontmatter に、認証情報を除いた `repository: ホスト名/所有者/リポジトリ名` を設定します。単独の ID を使う場合は `repository: local:<ID>`、特定の作業ディレクトリに限る場合は `repository: directory:<絶対パス>` を設定します。移行が揃った版に `projects/.repository-routing-v1` を置くと、接続先や適用範囲を確認できない旧形式のファイルを自動選択の対象から外します。

## 指示文と skill を置かない理由

2026-12-05 に、この repo の実際の不具合修正 2 件をお題にして、指示文の量だけを変えた 3 条件を各 3 回ずつ試しました。条件は、共通指示・全 skill・agent 定義・rules・pstack を入れた版、repo の AGENTS.md とこの repo 向けの skill 3 本だけの版、3 行の最小の AGENTS.md だけの版です。採点は隠しテスト、追加の負荷テスト、commit の作法、別系統のモデル (Codex) による盲検の判定で 10 点満点にしました。中央値は順に 9.1、9.5、9.5 でした。事前に決めた規則 (多い側が少ない側に中央値で 2 点以上勝たなければ、多い側にだけある文を消す) に従い、共通指示、skill、agent 定義、rules、pstack とそれを配備する仕組みを削除しました。

この試験のお題は、どの条件でも 8.7 点以上になる難しさでした。長い作業や、ほかの repo の作業で指示文が効くかどうかは測っていません。消した文と仕組みは、削除した commit の親から取り出せます (`git log --diff-filter=D -- codex/AGENTS.md` で commit を探せます)。戻す場合も、同じ形式の試験で多い側が勝つことを確かめてからにします。

## コンテキストの圧縮

圧縮の要約に残す内容は指定していません。Codex は OpenAI のサーバー側で圧縮するため、`compact_prompt` は使われず、要約の中身を指定できません。

圧縮の直後には、両エージェントで `agent-shared/hooks/compaction-recovery.sh` が SessionStart hook (matcher `compact`) として動きます。要約を次の行動の指示として扱わないこと、計画とルールを正とすること、圧縮だけを理由に承認を求め直さないことを、追加のコンテキストとして渡します。引数 `claude` / `codex` で、現在の作業を確かめる手段 (TaskList / 計画) を切り替えます。

## バックグラウンド処理の確認

監視 hook は、エージェントがバックグラウンドのタスク (シェルのコマンド・子エージェント) を起動したまま、結果を待つだけになる状態を防ぎます。確認はターンの終了から 10 分後、その 20 分後、その 40 分後、以後 40 分ごとに行います。間隔を 60 分以下に保つのは、Codex で待機から戻ったエージェントが 1 時間のプロンプトキャッシュを使えるようにするためです。Claude Code では進んでいる間はエージェントを起こさないため、2 回目以降の確認で起こした場合はキャッシュが切れていることがあります。

Claude Code では `task-monitor-claude.sh` が Stop hook (`asyncRewake`) として待機します。確認のたびに、タスクの出力の末尾 (子エージェントは会話記録の直近の操作と本文) を判定役の Haiku へ渡します。判定役は前回の確認時と比べて、進んでいるか、止まっているか、判断できないかを返します。進んでいる間はエージェントを起こさないため、エージェントのトークンを使いません。止まっている・判断できない場合は、判定理由と出力の末尾を添えてエージェントを起こし、タスクを止めて原因を調べ、直すか別の方法でやり直すよう指示します。判定役の呼出しに失敗した場合も、止まったタスクを見逃さないよう、判断できないものとして起こします。タスクが終われば Claude Code 自身がエージェントを起こし、次のターン終了で数え直します。出力をすべてファイルへ向けたコマンドは判定役から進み具合が見えず、確認のたびに起こすことになるため、進み具合を標準出力にも出してください。

前面で動くコマンドの間は、エージェントもこの監視も動けません。Claude Code は上限を過ぎた前面のコマンドをバックグラウンドへ移すため、移った後はこの監視の対象になります。前面で監視されずに待つ時間を短く保つため、`claude/settings.json` で上限の最大値 (`BASH_MAX_TIMEOUT_MS`) を既定の上限と同じ 5 分にしています。

Codex は待機中のエージェントを起こせないため、`task-monitor-codex.sh` が実行中の子エージェントとバックグラウンドのコマンドを記録し、残っている間はターンの終了を止めます。Linux と macOS では、hook がターン終了時にコマンドの呼び出し ID を実行中のプロセスと照合します。起動を拒否されたコマンドや終了済みのコマンドは待機対象から外します。OS がプロセスの環境変数を隠す場合や、ほかの OS でプロセスを照合できない場合、hook は Codex の終了記録を確認します。状態が分からない呼び出しが残れば、hook はエージェントに元のツールの返答を一度だけ確認させます。エージェントは返答にある実行中のセッション ID で結果を回収します。止めるときは、`wait_agent` または空の `write_stdin` で予定の時間だけ待ってから最新の内容を確かめるよう指示します。`wait_agent` の待ち時間は hook が予定の値へ書き換え、戻るたびに子の rollout の直近の操作と本文を渡します。進んでいるかはエージェント自身が判断します。停滞と意図した待機の見分け方は、Claude Code の判定役に渡す基準と共通です。待ち時間は、利用者の入力、子の起動・再依頼、新しいバックグラウンドのコマンドで 10 分から数え直します。エージェントがツールを一度も呼ばないままターンを終えることが 3 回続いたら、止めるのをやめ、残っているタスクを報告させます。空の `write_stdin` で 40 分待てるよう、`codex/config.toml` の `background_terminal_max_timeout` を 40 分にしています。Codex の Stop hook は `task-monitor-codex.sh stop` を直接呼び出します。Codex の `/hooks` でこの登録を信頼すると、未回収の処理がある間だけターンの終了を止めます。既存の起動時 hook の信頼設定を引き継ぐため、取り除いた起動時の登録位置には空のグループを置いています。

Codex の hook を変更した場合は `/hooks` で信頼し直してください。
