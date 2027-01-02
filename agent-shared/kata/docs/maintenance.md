# 旧 kata の利用と保守

以下は旧プラグインを使う場合の手順です。[一時停止中](../../../docs/agents.md#旧プラグインの一時停止)はプラグインを導入しません。

kata は、上流の開発ワークフローを Claude Code・Codex・OpenCode・Antigravity で使えるようにした派生版です。共通の変換を適用し、4 版の生成物を同じ入力から再現します。Cursor への対応、独自のエージェントハーネス、外部テレメトリーサービスは対象外です。

## 上流と採用コミット

- 上流: `https://github.com/cursor/plugins` の `pstack/`
- 採用コミット: `ee0b0d82edfc0b352f78943a4703b7866d0f98e6` (版 0.15.50)
- 上流の写し: `agent-shared/pstack/`。kata が配布する `statechart` のテストデータも上流の内容で収録します。採用コミットは `UPSTREAM`、`upstream.json`、`inventory.json` に記録します。
- 生成規則: 上流の `scripts/generate-pstack-harness-trees.mjs` と同じ規則を、`agent-shared/bin/pstack-plugin.mjs` が dotfiles 向けに再現しています。kata はその上に共通変換を重ねます。
- ライセンス: 上流の MIT ライセンスと著作権表示 (`LICENSE`) をそのまま維持します。

## 構成

```text
agent-shared/kata/
├── upstream.json        採用した上流コミットと版
├── inventory.json       全構成要素の採用方針 (機械可読)
├── profiles.json        モデル・コンテキスト・Principles・計測の設定
├── adapters/            CLI ごとの読み替え表と共通ワークフロー
├── scripts/
│   ├── kata-transform.mjs  共通変換 (名前空間・置換・制限)
│   ├── build.mjs           4 版を生成する
│   ├── validate.mjs        棚卸し・生成物・設定を検証する
│   ├── sync.mjs            上流の変更を検出して方針で分類する
│   ├── kata-record.py      計測イベントを JSONL へ追記する
│   └── kata-usage.py       計測イベントと agent-runs を集計する
└── dist/
    ├── claude/          Claude Code 用プラグイン (生成物)
    ├── codex/           Codex 用マーケットプレイス (生成物)
    ├── opencode/        OpenCode 用の skill と agent (生成物)
    └── antigravity/     Antigravity 用プラグイン (生成物)
```

生成物は手作業で編集しません。変換を変えるときは `kata-transform.mjs` か設定を直して再生成します。`dist/` は既存の pstack 生成物と同じ方針で Git 管理し、`build --check` で原典と設定からのずれを検出します。

## 公式との違い

| 区分 | 内容 |
| --- | --- |
| 維持 | Playbooks と Principles の工程・起動条件を維持します。`no-comments`・`unslop`・`technical-writing`・`reflect`・`sharpen`・`reframe`・`teach` を含みます。`swarm` による独立作業の並列化を保ちます。テストと実動作確認に加え、`prove-it-works`・`blast-radius` などの検証も残します。 |
| 適応 | 名前空間を kata に統一し、Arena を設計比較に限定します。子のコンテキストは `scoped` と `full` から選べます。仕様と受入条件は実装前に凍結します。Principles の適用範囲と役割別のモデルを設定できます。 |
| 置換 | 敵対的多モデルレビューを廃止し、コードレビューを dotfiles の `review-gate` (Spec と Correctness のレーン) へ委譲します。設計や計画の論点は通常の設計検討で扱い、新しい敵対的レビュー機構は作りません |
| 除外 | Cursor Automations とその専用スキル群を外します。Cursor 専用の manifest・アセット・Bugbot 専用参照も除外します。 |

`deslop` は上流 `pstack/` には無く、別プラグイン由来の managed skill です。kata は配備先に存在するときだけ使い、欠けるときはその旨を伝えて進みます。`check` の対象は `inventory.json` の全構成要素で、未分類の上流変更は `validate` と `sync` の両方で失敗します。

## 生成と検証

```sh
node agent-shared/kata/scripts/build.mjs          # 4 版を生成する
node agent-shared/kata/scripts/build.mjs --check  # 生成物が原典と設定から再現できるか確かめる
node agent-shared/kata/scripts/validate.mjs       # 棚卸し・参照・残存名・設定を検証する
bash tests/kata.sh                                # 決定的生成・計測・実 CLI 検証を含む一式
node tests/kata-update.mjs                        # 候補が検証を通るまで、採用済みの写しを保つこと
bash tests/kata-opencode.sh                        # OpenCode の配備と agent の読み込みを確かめる
bash tests/kata-antigravity.sh                     # Antigravity のプラグインと skill の読み込みを確かめる
```

通常の生成・検証・更新検出に LLM は不要です。同じ入力からは同じ生成物が得られ、生成処理は冪等です。

## 配置方法

dotfiles の `setup.sh` が 4 版を配備します。Claude Code と Codex に導入や更新だけを行う手順は[導入ガイド](../dist/claude/docs/guide/01-setup.md#install-the-plugin)にあります。OpenCode と Antigravity は `setup.sh` が作るリンクから生成物を読みます。

## review-gate との連携

レビュー工程は省略しません。`kata-mode` は仕様と受入条件の凍結を求め、実装後に dotfiles の `review-gate` へ次を渡します。

- 凍結した仕様と受入条件
- 全差分と untracked ファイルの本文
- テストや実動作確認の結果

`review-gate` は Spec と Correctness を別の観点で判定します。修正必須の指摘は修正し、指摘した担当が再確認します。自動出荷では現在の差分に対する review-gate の合格、独立した実動作確認、CI の成功がそろうまでマージを止めます。kata は現在の Skill 一覧から既存の `review-gate` を呼び出します。

## Arena の限定

Arena は設計案の比較に限定します。大規模な設計や複数の有力案がある設計など、独立した提案を得る価値がある場合に使います。候補数の既定は 2 で、両ハーネスが使えるときは Claude と Codex を 1 ずつ割り当てます。親が提案を読み、根拠を示して採用案を決め、必要であれば優れた部分を統合します。

実装やレビューを競わせたり、敵対的な問題探索を行ったりするためには使いません。小規模変更では機械的に起動しません。候補は型・署名・境界を示す設計案を作り、検討した別案と理由を添えます。設計上の問いを確かめる場合だけ、小規模な試作を行えます。

## scoped と full

子のコンテキスト供給には 2 つのモードがあります。既定は `scoped` です。

- `scoped`: 親が目的・範囲・仕様・受入条件・工程・関連する原則・プロジェクト固有の指示・共通の品質基準・テスト要件・制約・確定した判断を依頼文に含めます。子は関連する手順を読み、必要に応じて資料を追加取得できます。
- `full`: 上流相当の供給です。子が `kata-mode` の本文全体を読みます。

既定を変えるときは `profiles.json` の `context.default` を `full` に設定し、生成と再導入を行います。個別の依頼でもモードを指定できます。モードは計測記録に残るので、品質と消費量を比較できます。

## モデルと推論強度

設定は `profiles.json` にあり、生成物では `policies/models.json` です。設計・実装・調査・検証の役割ごとに、実行先の CLI とモデル・推論強度を指定できます。Arena では候補ごとに指定します。

モデルと推論強度は個別に決めます。役割の設定が `inherit` なら、委譲先の CLI の既定値を使います。その値も `inherit` の場合は次の順で決めます。

1. 別の CLI に渡す場合は、Arena の候補と判定役も含め、委譲先の手順で値を選んで起動時に渡します。
2. 同じ CLI で動く Arena の候補は親から継承します。同じ CLI の子で利用者の `kata-models` に `inherit` と明記した項目も、起動引数を省いて親から継承します。
3. その他の子には、Codex・Claude Code では委譲手順の作業別の表で値を選んで渡します。他の CLI では親から継承します。

配布時の設定で作業別の選択に戻すには、該当する項目を `kata-models` から外します。

`kata-models` の役割設定が `profiles.json` に優先します。共通 Skill は役割名を参照します。読み替え表は Claude Code では `model` と `effort`、Codex では `model` と `reasoning_effort` に変換します。Codex の現在のモデル名は dotfiles の `codex-model` スクリプトで解決します。設定したモデルが使えないときは、その旨を伝えます。別モデルへの切り替えには承認が必要です。上位モデルへの自動変更は行いません。`review-gate` は従来のモデル設定を使います。

利用者が役割ごとのモデルを変えるときは `profiles.json` を直して再生成するか、`setup-kata` で `kata-models` ルールファイル (`~/.claude/rules/kata-models.md`、`~/.codex/kata-models.md`) を書きます。

## Claude と Codex の相互利用

設計比較や調査・独立作業では、他方のハーネスへ委譲できます。`review-gate` も両系統にレビューを依頼します。これらの起動には dotfiles の委譲手順を使います。

レビューは `cross-cli-review` の起点となる CLI の節に従います。設計比較・調査・独立作業の委譲は `agent-delegation` に従います。呼び出し先が Codex なら `codex exec`、Claude Code なら `claude -p` が非対話実行の入口です。

依頼文には担当作業のほかに、親の実行 ID と再委譲の許容範囲を書きます。子が kata の全ワークフローを再帰的に始めたり、レビューを再起動したりしないよう、深さを制御します。同一ハーネスで完結する方が合理的な作業まで機械的に他方へ渡す必要はありません。

## Principles の適用設定

プロジェクトの `.kata/principles.json` を優先します。指定がなければ技術スタック別の設定、kata の共通設定、上流の原則の順に参照します。複数の技術スタックがある場合は対象領域ごとに判定します。`enabled` で適用し、`disabled` で省略します。`inherit` は次の設定を参照します。`adapted` で適用方法を指定できます。たとえば `stacks.ruby` の原則名に `{"state":"adapted","guidance":"既存の検証コマンドを使う"}` を設定します。必須の検証工程は引き続き実施します。

## 計測

kata は実行・委譲・レビュー結果を `tools/kata-record.py` で JSONL に記録します。Claude Code と Codex のプラグインは hook でも取得できる実行情報を追記します。OpenCode と Antigravity は司令塔が共通ワークフローに従って記録します。`tools/kata-usage.py` が記録をタスクに結び付けて集計します。既定の保存先は `~/.local/state/kata/events.jsonl` です。`profiles.json` の `measurement` で保存先と有効・無効を設定できます。プロンプト全文やソースコードは保存しません。

Codex で使用量も集計するには、導入後のセッションで `/hooks` を開き、kata の計測 hook の内容を確認して信頼します。スクリプトが更新された場合は Codex が再確認を求めます。

```sh
python3 agent-shared/kata/dist/claude/tools/kata-usage.py --compare scoped,full
python3 agent-shared/kata/dist/claude/tools/kata-usage.py --format text
```

タスク別のほかに、ハーネス・モデル・コンテキストモード・Skill・Playbook・工程・kata 版で集計できます。記録には実行 ID・親子セッション・開始時刻と終了時刻を含めます。ハーネス・モデル・推論強度・kata 版・上流コミット・モード・使用した Playbook と Skill も保存します。使用量と品質はトークン・テスト結果・再試行回数に加え、`review-gate` の初回通過率と再実行回数を集計します。

正確性については次を守ります。

- 累積値と増分値を混同しません。累積値はセッションと実行ごとに最後の値を数えます。
- 親と子の使用量を二重集計しません。
- 実測値、推定値、取得不能を区別します。取得不能を成功値や 0 として扱いません。
- 両ハーネスの元の定義を保持し、異なる指標を同一視しません。料金とサブスクリプション利用枠も区別します。
- 計測だけで LLM を起動しません。計測の失敗で通常作業を止めません。
- 外部テレメトリーサービスへ送信しません。計測は設定で無効化できます。

Skill・Playbook・工程別のトークンは、実行全体の使用量を当該タグに割り当てた推定値です。比較ではタスク・開始時のコード・CLI・モデル・テスト・レビュー条件をそろえます。`scoped` と `full` は別実行として記録し、必要なら公式相当の構成を加えます。完遂率と完遂 1 件当たりの使用量を比べます。レビューの初回通過率・再試行回数・総時間も確認します。

## 上流の更新

```sh
bash agent-shared/kata/scripts/sync                 # 変更の検出と方針による分類
node agent-shared/kata/scripts/sync.mjs --update-pin  # 変換と検証を通った候補を採用する
```

`sync` は公式リポジトリをキャッシュへ取得し、採用コミットからの変更を報告します。分類には `inventory.json` の `inherit`・`adapt`・`replace`・`exclude`・`evaluate` を使います。

- 維持対象の改善は原則として取り込みます。
- kata 独自の変換と重なる部分は変換規則を適用し、構造が変わって規則が当てはまらなければ失敗として報告します。
- 削除・置換対象の変更は方針を維持し、除外対象に重要な変更があったことは検出できます。
- 新しい Skill や Principle は未分類として失敗します。内容と依存関係を確認し、`inventory.json` へ方針を記録してから取り込みます。一度決めた方針は規則として残り、以後は決定的に処理します。
- モデル設定の変更は kata の設定と変換規則を優先します。

`--update-pin` は一時領域で候補から 4 版を生成し、検証を通った場合に上流の写しと採用記録を更新します。ローカルの写しに変更がある場合や候補の検証が失敗した場合は採用を止めます。読み替え表の追加が必要なら、`adapters/` にある対象 CLI の原典を更新します。Antigravity の原典は `adapters/antigravity.json` です。候補採用後は `build.mjs` で配布用の 4 版を更新し、「生成と検証」のテストを実行します。

## 実 CLI での検証

`bash tests/kata.sh` は一時環境で両 CLI の登録・導入と生成物の検証を実行します。`KATA_SMOKE=1` を付けると認証済みの CLI で専用 agent を起動します。この試験は利用枠を使います。Codex では、最新の `kata@kata-codex` と `kata-agent` を配備した認証済みの設定ディレクトリを `KATA_CODEX_SMOKE_HOME` で指定します。指定がなければ一時ディレクトリを使い、Codex が未ログインを返した場合は Codex のモデル起動を省略します。

## 変更の記録

採用・変換・置換・除外の判断と理由は `inventory.json` と Git の履歴から追跡できます。将来の保守は特定のモデルやエージェントに依存しません。
