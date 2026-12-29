#!/usr/bin/env bash
set -eu

# プロジェクトと hook の信頼の表と、dotfiles 内の kata の marketplace の表と slate MCP の表は、値が
# マシンごと (または端末だけの秘密) なので追跡しない。モデルの指定 (model と model_reasoning_effort) も
# 端末ごとの選択として控えへ移し、コミットからは落とす。
# Codex が実際に読む設定 (CODEX_HOME の config.toml) を clean するときだけ、その表をマシンに控える。
# smudge-codex-config.sh が checkout のたびに控えを書き戻す。控えは clean が走ったときに更新されるので、
# Codex が表を足した直後に clean を通らない書き直し (reset --hard など) をすると、その追加分は失われる。
store="${XDG_STATE_HOME:-$HOME/.local/state}/codex-config/trust.toml"
# 稼働中の設定 (CODEX_HOME か ~/.codex の config.toml がこの checkout を指すとき) だけ控える。
# 個別リンク配備では ~/.codex 自体は実ディレクトリのため、ファイルの実パスで判定する。
live_dir="${CODEX_HOME:-$HOME/.codex}"
is_live_config() {
  local target
  [ "$live_dir" -ef codex ] && return 0
  [ "$live_dir/config.toml" -ef codex/config.toml ] && return 0
  [ -L "$live_dir/config.toml" ] || return 1
  target=$(readlink "$live_dir/config.toml") || return 1
  case "$target" in
    /* | ?:/*) ;;
    *) target="$live_dir/$target" ;;
  esac
  [ "${target##*/}" = config.toml ] && [ "${target%/*}" -ef codex ]
}
snapshot=
if is_live_config; then
  mkdir -p "${store%/*}"
  snapshot=$(mktemp "$store.XXXXXX")
  trap 'rm -f "$snapshot"' EXIT
fi

# 控えのパスは環境変数で渡す。awk -v はバックスラッシュを解釈するので、Windows 形式のパスが崩れる。
snapshot="$snapshot" awk '
# 空行は次の行が来るまで保留し、連続する空行と末尾の空行を出さない。
function emit(line) {
  if (line ~ /^[[:space:]]*$/) {
    if (printed) pending_blank = 1
    return
  }
  if (pending_blank) print ""
  print line
  pending_blank = 0
  printed = 1
}

/^[[:space:]]*\[/ {
  in_table = 1
  keep_table = ($0 ~ /^[[:space:]]*\[(projects|hooks\.state)\./ || $0 ~ /^[[:space:]]*\[marketplaces\.kata-codex\][[:space:]]*$/ || $0 ~ /^[[:space:]]*\[mcp_servers\.slate\][[:space:]]*$/)
  skip_table = keep_table || ($0 ~ /^[[:space:]]*\[(tui\.model_availability_nux|marketplaces\.openai-bundled|marketplaces\.openai-primary-runtime|mcp_servers\.node_repl(\..*)?|mcp_servers\.cua_repl)\][[:space:]]*$/)
}

skip_table {
  if (keep_table && ENVIRON["snapshot"] != "") print > ENVIRON["snapshot"]
  next
}

# 表の外にあるモデルの指定は端末ごとの選択なので控えへ移す。
!in_table && /^[[:space:]]*(model|model_reasoning_effort)[[:space:]]*=/ {
  if (ENVIRON["snapshot"] != "") {
    if (!top_level_marked) {
      print "# __dotfiles_top_level__" > ENVIRON["snapshot"]
      top_level_marked = 1
    }
    print > ENVIRON["snapshot"]
  }
  next
}

/^[[:space:]]*(notify|NODE_REPL_TRUSTED_BROWSER_CLIENT_SHA256S)[[:space:]]*=/ {
  next
}

{
  emit($0)
}
'

if [ -n "$snapshot" ]; then
  mv -f "$snapshot" "$store"
fi
