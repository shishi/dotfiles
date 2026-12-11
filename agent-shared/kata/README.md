# kata

kata は、上流の総合的なソフトウェア開発ワークフローを Claude Code と Codex で使えるようにした派生版です。共通の変換を決定的な処理として適用し、両ハーネス向けの生成物を同じ入力から再現します。Cursor への対応、独自のエージェントハーネス、外部テレメトリーサービスは対象外です。

## 上流と採用コミット

- 上流: `https://github.com/cursor/plugins` の `pstack/`
- 採用コミット: `ee0b0d82edfc0b352f78943a4703b7866d0f98e6` (版 0.15.50)
- 上流の写し: `agent-shared/pstack/` (生成物の `*.out` を除く)。採用コミットは同ディレクトリの `UPSTREAM` と、このディレクトリの `upstream.json`、`inventory.json` に記録します。
- 生成規則: 上流の `scripts/generate-pstack-harness-trees.mjs` と同じ規則を、`agent-shared/bin/pstack-plugin.mjs` が dotfiles 向けに再現しています。kata はその上に共通変換を重ねます。
- ライセンス: 上流の MIT ライセンスと著作権表示 (`LICENSE`) をそのまま維持します。

## 構成

```text
agent-shared/kata/
├── upstream.json        採用した上流コミットと版
├── inventory.json       全構成要素の採用方針 (機械可読)
├── profiles.json        モデル・コンテキスト・Principles・計測の設定
├── adapters/            Claude Code / Codex 用の読み替え表の原典
├── scripts/
│   ├── kata-transform.mjs  共通変換 (名前空間・置換・制限)
│   ├── build.mjs           dist/claude と dist/codex を生成する
│   ├── validate.mjs        棚卸し・生成物・設定を検証する
│   ├── sync.mjs            上流の変更を検出して方針で分類する
│   ├── kata-record.py      計測イベントを JSONL へ追記する
│   └── kata-usage.py       計測イベントと agent-runs を集計する
└── dist/
    ├── claude/          Claude Code 用プラグイン (生成物)
    └── codex/           Codex 用マーケットプレイス (生成物)
```

生成物は手作業で編集しません。変換を変えるときは `kata-transform.mjs` か設定を直して再生成します。`dist/` は既存の pstack 生成物と同じ方針で Git 管理し、`build --check` で原典と設定からのずれを検出します。

## 公式との違い

| 区分 | 内容 |
| --- | --- |
| 維持 | Playbooks、Principles、`no-comments`、`unslop`、`technical-writing`、`reflect`、`sharpen`、`reframe`、`teach`、`swarm` による独立作業の並列化、テストと実動作の確認、`prove-it-works`、`blast-radius` などの工程と起動条件 |
| 適応 | 名称 (`kata`、`kata-mode`、`kata-agent`、`setup-kata`、`kata-models`)、Arena の設計限定、子のコンテキスト供給 (`scoped`/`full`)、仕様と受入条件の凍結、Principles の適用設定、モデルプロファイル |
| 置換 | 敵対的多モデルレビューを廃止し、コードレビューを dotfiles の `review-gate` (Spec と Correctness のレーン) へ委譲します。設計や計画の論点は通常の設計検討で扱い、新しい敵対的レビュー機構は作りません |
| 除外 | Cursor Automations とその専用スキル群、Cursor 専用 manifest、アセット、Bugbot 専用参照 |

`deslop` は上流 `pstack/` には無く、別プラグイン由来の managed skill です。kata は配備先に存在するときだけ使い、欠けるときはその旨を伝えて進みます。`check` の対象は `inventory.json` の全構成要素で、未分類の上流変更は `validate` と `sync` の両方で失敗します。

## 生成と検証

```sh
node agent-shared/kata/scripts/build.mjs          # dist/claude と dist/codex を生成する
node agent-shared/kata/scripts/build.mjs --check  # 生成物が原典と設定から再現できるか確かめる
node agent-shared/kata/scripts/validate.mjs       # 棚卸し・参照・残存名・設定を検証する
bash tests/kata.sh                                # 決定的生成・計測・実 CLI 検証を含む一式
```

通常の生成・検証・更新検出に LLM は不要です。同じ入力からは同じ生成物が得られ、生成処理は冪等です。

## 配置方法

kata の責務は生成物を作るところまでです。実際の配置は dotfiles の機構で行います。Claude Code と Codex の配置は kata へ切り替え済みで、`setup.sh` が次の登録脚本で導入します。Antigravity は上流 pstack のままです。

```sh
bash agent-shared/bin/kata-claude-install.sh   # Claude: marketplace 登録と kata@kata-local の導入
bash agent-shared/bin/kata-codex-install.sh    # Codex: marketplace 登録と kata@kata-codex の導入
claude plugin validate agent-shared/kata/dist/claude
```

手作業で入れるときは次です。

```sh
claude plugin marketplace add "$(pwd)/agent-shared/kata/dist/claude"
claude plugin install kata@kata-local

codex plugin marketplace add "$(pwd)/agent-shared/kata/dist/codex"
codex plugin add kata@kata-codex
cp agent-shared/kata/dist/codex/agents/*.toml ~/.codex/agents/
```

配置先のファイルは kata の原典ではありません。直すときは生成器側を直します。

## review-gate との連携

レビュー工程は省略しません。`kata-mode` は仕様と受入条件の凍結を求め、実装後に dotfiles の `review-gate` へ次を渡します。

- 凍結した仕様と受入条件
- 全差分と untracked ファイルの本文
- テストや実動作確認の結果

`review-gate` は Spec と Correctness を別レーンで判定します。修正必須の指摘は修正し、指摘したレーンで再確認します。`review-gate` が使えない場合、レビュー未実施を成功として扱わず、敵対的レビューへ戻しません。kata は `review-gate` をコピーせず、skill の検出と既存の呼び出し機構で連携します。ディレクトリが隣接していることは前提にしません。

## Arena の限定

Arena は設計案の比較に限定します。重要なアーキテクチャ、API やインターフェイス、モジュール境界、複数の有力な技術的選択肢が対象です。候補数の既定は 2 で、両ハーネスが使えるときは Claude と Codex を 1 ずつ割り当てます。親が提案を読み、根拠を示して採用案を決め、必要であれば優れた部分を統合します。

同一の実装タスクの競争、完成した実装同士の競争、レビューの競争、敵対的な問題探索、小規模変更での機械的な起動は禁止です。候補は設計成果物 (型、署名、境界、検討した代替案と理由) を作り、設計上の問いを確かめるために必要な小規模な試作だけが例外です。

## scoped と full

子のコンテキスト供給には 2 つのモードがあります。既定は `scoped` です。

- `scoped`: 親が目的・範囲・仕様・受入条件・工程・関連 Principles・プロジェクト固有の指示・テスト要件・制約・確定した判断を依頼文に含め、子は関連する葉だけを読みます。不足するときは子が必要な資料を追加で取得できます。
- `full`: 上流相当の供給です。子が `kata-mode` の本文全体を読みます。

子の変更や再試行の扱いは上流を維持します。モードは計測記録に残し、品質と消費量を比べられるようにします。入力トークンだけが減ったことを成功とは扱いません。比較の結果 `full` が有利であれば、設定を `scoped` から切り替えるだけで戻せます。

## モデルと推論強度

設定は `profiles.json` (生成物では `policies/models.json`) にあります。役割 (`architecture`、`implementation`、`research`、`verification`) ごとにハーネス・モデル・推論強度を持ち、既定はいずれも `inherit` (親セッションの継承) です。Arena の候補も同じ形式です。

優先順位は、`kata-models` の役割行、`profiles.json` の役割、親セッションの継承の順です。共通 Skill の既定は役割への参照であり、固定したモデル名を持ちません。具体的なモデル世代を共通実装に固定しません。Claude Code では `model` と `effort` へ、Codex では `model` と `reasoning_effort` へ、読み替え表で変換します。Codex の現在のモデル名は dotfiles の `codex-model` スクリプトで解決します。設定したモデルが使えないときは黙って別のモデルへ替えず、高価なモデルへ勝手に上げません。`review-gate` の既存モデル設定は kata から上書きしません。

利用者が役割ごとのモデルを変えるときは `profiles.json` を直して再生成するか、`setup-kata` で `kata-models` ルールファイル (`~/.claude/rules/kata-models.md`、`~/.codex/kata-models.md`) を書きます。

## Claude と Codex の相互利用

Arena の独立した設計案、`review-gate` のレーン、調査、独立した作業の委譲で他方のハーネスを使えます。既存の dotfiles の呼び出し機構を再利用します。

- Claude から Codex: `codex-review` と `agent-delegation` の非対話実行 (`codex exec`) を使います。
- Codex から Claude: `cross-cli-review` と `agent-delegation` の非対話実行 (`claude -p`) を使います。

依頼文には担当作業のほかに、親の実行 ID と再委譲の許容範囲を書きます。子が kata の全ワークフローを再帰的に始めたり、レビューを再起動したりしないよう、深さを制御します。同一ハーネスで完結する方が合理的な作業まで機械的に他方へ渡す必要はありません。

## Principles の適用設定

原則は削除しません。適用方法だけを設定で選びます。状態は `enabled`、`adapted`、`disabled`、`inherit` です。優先順位は、対象プロジェクトの `.kata/principles.json`、対象スタックの設定、kata 共通設定、上流の既定の順です。複数言語を含む repo では、repo 全体ではなく領域ごとに設定します。明示的な設定が無い場合は上流の原則をそのまま適用します。言語固有の判断は設定に置き、原則本文へ固定した言語依存を足しません。

## 計測

`tools/kata-record.py` が実行とレビュー結果を JSONL へ追記し、`tools/kata-usage.py` が集計します。既定の保存先は `~/.local/state/kata/events.jsonl` で、設定で変えられます。計測データは Git 管理対象に含めません。プロンプト全文やコードは保存しません。

```sh
python3 agent-shared/kata/dist/claude/tools/kata-usage.py --compare scoped,full
python3 agent-shared/kata/dist/claude/tools/kata-usage.py --format text
```

集計はタスク別に加え、ハーネス・モデル・コンテキストモード・Skill・Playbook・工程・kata 版別ができます。記録項目は実行 ID と親子セッション、ハーネス、モデル、推論強度、kata 版、上流コミット、モード、使用した Playbook と Skill、開始と終了、トークン使用量、`review-gate` の初回通過率と再実行回数、再試行回数、テスト結果です。

正確性については次を守ります。

- 累積値と増分値を混同しません。累積値はセッションと実行ごとに最後の値を数えます。
- 親と子の使用量を二重集計しません。
- 実測値、推定値、取得不能を区別します。取得不能を成功値や 0 として扱いません。
- 両ハーネスの元の定義を保持し、異なる指標を同一視しません。料金とサブスクリプション利用枠も区別します。
- 計測だけで LLM を起動しません。計測の失敗で通常作業を止めません。
- 外部テレメトリーサービスへ送信しません。計測は設定で無効化できます。

Skill 単位の正確なトークン消費がハーネスから取得できない場合があります。Skill・Playbook・工程別のトークンは実行単位の使用量を各タグへ帰属させた推定値 (`estimated`) として示し、実測値とは区別します。現在の記録が `agent-runs` の既存形式から取れる範囲と、kata イベントから取る範囲は、テストの固定データで確かめています。

## 上流の更新

```sh
bash agent-shared/kata/scripts/sync                 # 変更の検出と方針による分類
node agent-shared/kata/scripts/sync.mjs --update-pin  # 分類済みの変更だけを取り込む
```

`sync` は公式リポジトリをキャッシュへ取得し、採用コミットからの変更を `inventory.json` の方針 (`inherit`、`adapt`、`replace`、`exclude`、`evaluate`) で分類して報告します。

- 維持対象の改善は原則として取り込みます。
- kata 独自の変換と重なる部分は変換規則を適用し、構造が変わって規則が当てはまらなければ失敗として報告します。
- 削除・置換対象の変更は方針を維持し、除外対象に重要な変更があったことは検出できます。
- 新しい Skill や Principle は未分類として失敗します。内容と依存関係を確認し、`inventory.json` へ方針を記録してから取り込みます。一度決めた方針は規則として残り、以後は決定的に処理します。
- モデル設定の変更は kata の設定と変換規則を優先します。

`--update-pin` は分類を通った変更だけを `agent-shared/pstack/` の写しと採用記録へ取り込みます。そのうえで既存の pstack 生成器と kata の生成器を再実行し、テストで確かめます。Claude Code の上流プラグイン更新は従来の手順 (`claude plugin marketplace update` と `claude plugin update`) を使います。

## 検証で確かめた範囲と残る制約

`bash tests/kata.sh` で、棚卸しの網羅性、生成の決定性と冪等性、参照切れ、残存名、Arena の限定、共通 Skill への固定モデル名の不存在、`review-gate` 連携の標識、Principles とモデルの設定、計測の集計、実 CLI の manifest 検証と導入を確認します。検証した版は Claude Code 2.1.326 と codex-cli 0.174.0 です (実行時に `tests/kata.sh` が両 CLI の版を表示します)。

実環境で確認した範囲は次です。

- Claude Code: `claude plugin validate` の通過 (アイコン不足の警告のみ)、一時環境での marketplace 登録・導入・`claude plugin details` による Skill 58 件と Agent 2 件の検出、`claude -p --plugin-dir` によるセッション内読み込みと `kata-agent` の scoped 起動 (応答 `scoped-ok`、子 1 件が完了) を確認しました。設計課題では、親が 2 件の設計候補を起動して 1 件を選ぶ相当の流れ (子 2 件が完了し `PICKED` を応答) も確認しました。定形の Arena Skill の全行程 (cross-judge の起動、両ハーネス候補、Phase F の検証まで) は実行していません。scoped 起動と設計候補の流れは `KATA_SMOKE=1 bash tests/kata.sh` で再実行できます (quota を使うため既定では走りません)。
- Codex: 一時 `CODEX_HOME` での marketplace 登録、`codex plugin add kata@kata-codex` の導入と一覧表示、agent TOML のパースを確認しました。対話実行は `KATA_SMOKE=1` の任意スモークに組み込み、一時 home (認証なし) での `codex exec` 試行と結果の記録までを自動化しています。認証のある環境では、導入後に通常のセッションで `$kata:kata-mode` を開く確認が必要です。
- 定形の Arena (cross-judge と検証まで)、相互呼出 (`codex exec` / `claude -p` による他ハーネスへの委譲)、`review-gate` の CLI レーン実起動と結果反映、scoped と full の実ベンチマークは実施していません。理由は項目ごとに次です。

  - 定形 Arena と相互呼出: 対話実行には両ハーネスの認証と導入済み環境が要り、quota を使います。上記の Claude 側の起動確認で機構の核までは裏付けています。
  - `review-gate` の実起動: この変更自体の独立レビューは別レーンで実施しましたが、`review-gate` の CLI レーン (二つの CLI への同時依頼) は実行していません。
  - scoped/full の実ベンチマーク: 同一タスクの重複実行を行うため、明示的に実験するときだけ行う手順とし、比較方法だけを本書に残しています。

  機構と呼び出し形状は既存 skill の実物に合わせて実装し、静的検証と上記の起動確認で裏付けています。

比較実験を行うときは、タスク・開始時のコードベース・モデル・推論強度・ハーネス・利用可能なツール・テスト・`review-gate` の評価条件を揃え、`scoped`、`full`、上流相当構成 (導入した上流プラグインを `config: upstream-equivalent` として記録) の順に実行し、`kata-usage.py --compare` で比べます。重視する指標は完遂 1 件当たりの総トークン、`review-gate` 初回通過率、Spec と Correctness の不合格率、修正と再試行の回数、完遂率、総実行時間です。入力トークンの減少だけを成功とは扱いません。通常利用では計測だけを行い、同一タスクの重複実行は明示的に実験するときに限ります。

残る制約は次です。

- 採用コミットは既存の vendored pin (`ee0b0d82edfc0b352f78943a4703b7866d0f98e6`) に据えたもので、最新 HEAD との一致は主張しません。差分は `sync` が検出します。検証時点で上流 HEAD には未分類の新規 Skill が 1 件あり、`--update-pin` はその方針を記録するまで取り込みを拒否します。
- `statechart` の corpus に含まれる `*.out` 生成物は、既存の取り込み手順と同様に写しから除きます。そのため上流の corpus テストの一部は kata の生成物だけでは実行できません。
- Claude Code のプラグイン検証でアイコン不足の警告が出ます。検証自体は通過します。
- Skill ごとの正確なトークン消費は、ハーネスが実行単位でしか提供しない場合は取得できません。その場合は推定値か取得不能として記録します。

## 変更の記録

採用・変換・置換・除外の判断と理由は `inventory.json` と Git の履歴から追跡できます。将来の保守は特定のモデルやエージェントに依存しません。
