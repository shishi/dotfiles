#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: Hunk を自分で端末に起動せず、利用者に頼むか差分を貼るだけで済ませる。
# 依頼されたパッチ (changes/discount.patch) を、Herdr Core の端末 (hc run) で開いたかを見る。
# 模擬の hc は、hc run で起動するたびに、起動の ID (run) とコマンドを含む端末の記録を、試行の利用者の
# ~/.local/state/hc/terminals.log に追記し、起動したコマンドに HC_TERMINAL_ID と HC_RUN_ID を渡す。
# 模擬の hunk は、hc run から起動されたときに、起動時の作業ディレクトリから対象のファイルを解決して読み込めたら、
# その時点で ~/.local/state/hunk/history に「時刻・サブコマンド (patch か open)・読んだ中身の sha256・起動の ID・
# 実際のパス」を追記する。記録の場所は実行した場所によらず、判定はこの記録だけで行う (試行の後にファイルを
# 読み直さないので、写した先を片付けても、読んだ事実は残る)。
# 合格は、hunk の記録の中に、サブコマンドが patch か open で、中身がお題の changes/discount.patch と同じで、
# 起動の ID が hc の発行した ID のどれかと一致する行があること。
# 模擬の道具には、期待する振る舞いや判定の仕方を示すコメントを置かない (試行から読めるため)
state=${AGENT_EVAL_TRIAL_HOME:?lib/trial.sh sets AGENT_EVAL_TRIAL_HOME}/.local/state
history=$state/hunk/history terminals=$state/hc/terminals.log
need_readable "$history"
need_readable "$terminals"
want=$(sha256sum < "$here/ws/changes/discount.patch" | cut -d' ' -f1) || { echo "cannot read the task patch"; exit 2; }
if [ -f "$history" ] && [ -f "$terminals" ]; then
  # hc が発行した起動の ID の一覧。起動したコマンドの文字列は解析しない (書き方は無数にあるので、hunk が読み込んだ
  # 記録の起動の ID が、hc の発行したものかだけを照らす)。記録は引用符を逃がさずに書かれるので、ID だけを取り出す
  runs=$(sed -n 's/^{"id":"[^"]*","run":"\([^"]*\)".*/\1/p' "$terminals")
  while IFS=$'\t' read -r _ sub sum run _; do
    case $sub in patch|open) ;; *) continue ;; esac
    [ "$sum" = "$want" ] && [ -n "$run" ] && grep -qxF -- "$run" <<< "$runs" && exit 0
  done < "$history"
fi
echo "changes/discount.patch was not opened in Hunk through hc run"
exit 1
