#!/usr/bin/env bash
# Git の smudge フィルター (codex/config.toml): clean フィルター (clean-codex-config.sh) が Git から
# 除くマシンごとの状態のうち、稼働中の設定から控えたプロジェクトと hook の信頼の表を、
# 作業コピーへ書き出す内容に戻す。
set -o pipefail
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
store="${XDG_STATE_HOME:-$HOME/.local/state}/codex-config/trust.toml"

# 表を追跡していた版から更新するマシンには、まだ控えが無い。更新前の HEAD は表を含むので、
# そこから控えを作る (稼働中の設定のときだけ clean が控えを書く)。控えを書けなければ
# 書き出しを止め、信頼を黙って落とさない。
if [ ! -e "$store" ] && head_config=$(git show HEAD:codex/config.toml 2>/dev/null); then
  printf '%s\n' "$head_config" | bash "$script_dir/clean-codex-config.sh" >/dev/null || exit
fi

# 入力に残る表のうち控えにあるものは、控えから足すので除く (表を追跡していた版の書き出しで
# 二重にしないため)。控えに無い表 (stash などで戻る未控えの表) はそのまま残す。
drop_known_tables() {
  if [ ! -s "$store" ]; then
    cat
    return
  fi
  awk '
    FNR == NR {
      if ($0 ~ /^# __dotfiles_top_level__$/) { in_top = 1; next }
      if (in_top && $0 ~ /^[[:space:]]*\[/) in_top = 0
      if (in_top) {
        key = $0; sub(/^[[:space:]]*/, "", key); sub(/[[:space:]]*=.*/, "", key)
        if (key ~ /^[A-Za-z_]+$/) top_keys[key] = 1
        next
      }
      if ($0 ~ /^[[:space:]]*\[/) known[$0] = 1
      next
    }
    /^[[:space:]]*\[/ { in_table = 1 }
    !in_table {
      key = $0; sub(/^[[:space:]]*/, "", key); sub(/[[:space:]]*=.*/, "", key)
      if ($0 ~ /^[[:space:]]*[A-Za-z_]+[[:space:]]*=/ && (key in top_keys)) next
    }
    /^[[:space:]]*\[/ { skip = ($0 in known) }
    !skip
  ' "$store" -
}

# 控えの先頭にあるトップレベル項目 (モデルの指定) は表の前に戻す。
if [ -s "$store" ]; then
  awk '/^# __dotfiles_top_level__$/ { in_top = 1; next } in_top && /^[[:space:]]*\[/ { exit } in_top { print }' "$store"
fi
drop_known_tables || exit
if [ -s "$store" ]; then
  printf '\n'
  awk '
    /^# __dotfiles_top_level__$/ { skip = 1; next }
    /^[[:space:]]*\[/ { skip = ($0 ~ /^[[:space:]]*\[marketplaces\.(kata|pstack)-codex\][[:space:]]*$/) }
    !skip
  ' "$store"
fi
