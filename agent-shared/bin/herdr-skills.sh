#!/usr/bin/env bash
# Herdr の CLI が出す手引き (--skill) に repo の上書きを重ね、共有 skill を生成する。
# 手引きは端末に入っている CLI の版に合わせて変わるため、生成物は Git で管理しない。
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)" || exit 1
OVERLAYS="$REPO_ROOT/agent-shared/skill-overlays"

warn() { printf 'herdr-skills: WARN %s\n' "$*" >&2; }

generate() { # $1=skill name, $2=CLI that prints the manual
  local name="$1" cli="$2" overlay="$OVERLAYS/$1.md" manual agent dir tmp
  if ! command -v "$cli" >/dev/null 2>&1; then
    printf 'herdr-skills: %s is not installed; kept %s as is\n' "$cli" "$name"
    return 0
  fi
  [ -f "$overlay" ] || { warn "$overlay is missing"; return 1; }
  manual="$(mktemp "${TMPDIR:-/tmp}/herdr-skills.XXXXXX")" || return 1
  # 失敗や空の出力で既存の skill を壊さないよう、手引きを取得できたときだけ置き換える。
  if ! "$cli" --skill >"$manual" 2>/dev/null || [ ! -s "$manual" ]; then
    rm -f "$manual"
    warn "$cli --skill did not print a manual; kept $name as is"
    return 1
  fi
  # 手引きと上書きはホスト非依存のため、共有実体 (agent-shared/skills) だけに生成する。
  dir="$REPO_ROOT/agent-shared/skills/$name"
  mkdir -p "$dir" || { rm -f "$manual"; return 1; }
  tmp="$(mktemp "$dir/.SKILL.md.XXXXXX")" || { rm -f "$manual"; return 1; }
  # 生成物を直しても次の生成で消えるため、読んだエージェントが編集先を取り違えないよう本文に示す。
  if ! { cat "$overlay" && printf '\n<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/%s.md を編集します。 -->\n\n' "$name" && cat "$manual"; } >"$tmp" || ! mv "$tmp" "$dir/SKILL.md"; then
    rm -f "$tmp" "$manual"
    return 1
  fi
  rm -f "$manual"
}

# リンク先を存在しなくても解決できる形で返す (macOS の realpath は切れたリンクで失敗するため)。
link_target_path() {
  local target parent anc phys rest
  target="$(readlink "$1" 2>/dev/null)" || return 1
  case "$target" in
    /*) : ;;
    *) target="$(dirname "$1")/$target" ;;
  esac
  # 親だけを物理的に解決する。親が無い場合は字句のまま返す (旧配置へのリンク判定はこれで行う)。
  if parent="$(cd -P "$(dirname "$target")" 2>/dev/null && pwd -P)"; then
    printf '%s/%s\n' "$parent" "$(basename "$target")"
  else
    # 親が消えている場合は、存在する祖先を物理解決し、残りを字句で正規化する。
    anc="$(dirname "$target")"
    while [ ! -d "$anc" ] && [ "$anc" != "/" ]; do anc="$(dirname "$anc")"; done
    phys="$(cd -P "$anc" 2>/dev/null && pwd -P)" || return 1
    rest="${target#"$anc"/}"
    [ "$anc" = "/" ] && rest="${target#/}"
    # . を字句で畳む。Windows の Python は引数の /tmp などを C:/ 形式に変えるので使わない。
    # 消えた要素の後の .. は、その要素がリンクだった場合の行き先が分からないので解決しない。
    local out="${phys%/}" part
    while [ -n "$rest" ]; do
      part="${rest%%/*}"
      case "$rest" in */*) rest="${rest#*/}" ;; *) rest= ;; esac
      case "$part" in
        "" | .) ;;
        ..) return 1 ;;
        *) out="$out/$part" ;;
      esac
    done
    printf '%s\n' "${out:-/}"
  fi
}

# 生成スクリプトが書いたコピーかを判定する (署名コメントの有無で自作コピーと分ける)。
is_generated_copy() {
  local line expected="${2:-$(basename "$1")}"
  [ -f "$1/SKILL.md" ] || return 1
  while IFS= read -r line; do
    case "$line" in "<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/$expected.md を編集します。 -->") return 0 ;; esac
  done <"$1/SKILL.md"
  return 1
}

refresh_home_farms() {
  local farm entry pool_phys is_farm backup backup_n resolved
  pool_phys="$(cd "$REPO_ROOT/agent-shared/skills" 2>/dev/null && pwd -P)" || return 0
  local farms=("$HOME/.claude/skills" "$HOME/.codex/skills" "$HOME/.agents/skills")
  if [ -n "${CLAUDE_CONFIG_DIR:-}" ] && [ "$CLAUDE_CONFIG_DIR" != "$HOME/.claude" ]; then
    farms+=("$CLAUDE_CONFIG_DIR/skills")
  fi
  for farm in "${farms[@]}"; do
    [ -d "$farm" ] && [ ! -L "$farm" ] || continue
    is_farm=0
    for entry in "$farm"/*; do
      [ -L "$entry" ] || continue
      case "$(link_target_path "$entry")" in
        "$pool_phys"/*) is_farm=1; break ;;
      esac
    done
    [ "$is_farm" = 1 ] || continue
    # 共有先が消えた同名の配備リンクだけを掃除する。壊れたリンクでないものは残す。
    for entry in "$farm"/*; do
      [ -L "$entry" ] || continue
      [ "$(link_target_path "$entry")" = "$pool_phys/$(basename "$entry")" ] &&
        [ ! -e "$entry" ] && rm -f "$entry"
    done
    for entry in herdr-core herdr-app; do
      [ -e "$REPO_ROOT/agent-shared/skills/$entry" ] || continue
      if [ -L "$farm/$entry" ] && [ ! -e "$farm/$entry" ]; then
        # 移行で切れた旧配置へのリンクはプールへ付け替える。
        rm -f "$farm/$entry" || return 1
        ln -s "$REPO_ROOT/agent-shared/skills/$entry" "$farm/$entry" || return 1
        continue
      fi
      if [ -L "$farm/$entry" ]; then
        resolved="$(cd "$farm/$entry" 2>/dev/null && pwd -P)" || resolved=""
        if [ -n "$resolved" ] && [ -f "$resolved/SKILL.md" ] && is_generated_copy "$resolved" "$entry" &&
          [ "$resolved" != "$(cd "$REPO_ROOT/agent-shared/skills/$entry" 2>/dev/null && pwd -P)" ]; then
          rm -f "$farm/$entry" || return 1
          ln -s "$REPO_ROOT/agent-shared/skills/$entry" "$farm/$entry" || return 1
        fi
        continue
      fi
      if [ -d "$farm/$entry" ] && [ ! -L "$farm/$entry" ] && is_generated_copy "$farm/$entry" "$entry"; then
        # 生成した旧コピーは退避してプールリンクに切り替える。自作コピーは残す。
        mkdir -p "$farm.back.d" || return 1
        backup="$farm.back.d/$entry"
        backup_n=1
        while [ -e "$backup" ] || [ -L "$backup" ]; do
          backup="$farm.back.d/$entry.$backup_n"
          backup_n=$((backup_n + 1))
        done
        mv "$farm/$entry" "$backup" || return 1
      fi
      { [ -e "$farm/$entry" ] || [ -L "$farm/$entry" ]; } ||
        ln -s "$REPO_ROOT/agent-shared/skills/$entry" "$farm/$entry" || return 1
    done
  done
}

case "${1:-}" in
  sync)
    failed=0
    generate herdr-core hc || failed=1
    generate herdr-app herdr-app || failed=1
    refresh_home_farms || failed=1
    exit "$failed"
    ;;
  *)
    printf 'usage: herdr-skills.sh sync\n' >&2
    exit 1
    ;;
esac
