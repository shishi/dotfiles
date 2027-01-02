#!/bin/bash

if [[ $- == *i* ]]; then
  exec "$BASH" "$0" "$@"
fi

backup_path() {
  local target="$1" base="${2:-$1.back}" backup n=1
  backup="$base"
  while [ -e "$backup" ] || [ -L "$backup" ]; do
    backup="$base.$n"
    n=$((n + 1))
  done
  mv "$target" "$backup" || return 1
  echo "setup.sh: moved $target to $backup" >&2
  printf '%s\n' "$backup"
}

link_agent_path() {
  local source_path="$1" target_path="$2" source_type="${3:--d}" backup

  if ! test "$source_type" "$source_path"; then
    echo "setup.sh: missing $source_path" >&2
    return 1
  fi
  if [ -L "$target_path" ] && [ "$source_path" -ef "$target_path" ]; then
    if [[ "$target_path" = "$HOME/.agents/"* ]] && [ "$(readlink "$target_path")" != "$source_path" ]; then
      ln -sfn "$source_path" "$target_path"
      return
    fi
    if [ "$source_path" != "${shared_instructions:-}" ] || [ "$(readlink "$target_path")" = "$source_path" ]; then return 0; fi
  fi
  if [ "${source_path##*/}" = "${target_path##*/}" ] &&
    [ "${source_path%/*}" -ef "${target_path%/*}" ]; then
    echo "setup.sh: source and destination are the same path: $target_path" >&2
    return 1
  fi
  mkdir -p "${target_path%/*}" || return 1
  if [ "$source_type" = -f ] && [ -f "$target_path" ] &&
    { [ "$source_path" -ef "$target_path" ] || { [ ! -L "$target_path" ] && cmp -s "$source_path" "$target_path"; }; }; then
    local replacement="$target_path.setup.$$"
    ln -s "$source_path" "$replacement" || return 1
    mv -f "$replacement" "$target_path" && return 0
    rm -f "$replacement"
    return 1
  fi
  if [ -e "$target_path" ] || [ -L "$target_path" ]; then
    backup=$(backup_path "$target_path" "${4:-}") || return 1
  fi
  if ! ln -sn "$source_path" "$target_path"; then
    if [ -L "$target_path" ] && [ "$source_path" -ef "$target_path" ]; then return 0; fi
    if [ -n "${backup:-}" ] && [ ! -e "$target_path" ] && [ ! -L "$target_path" ]; then
      mv "$backup" "$target_path"
    fi
    echo "setup.sh: could not link $target_path to $source_path" >&2
    return 1
  fi
}

prepare_config_home() {
  local target="${1%/}"
  if [ ! -L "$target" ]; then
    if [ -d "$target" ]; then return 0; fi
    if [ ! -e "$target" ]; then mkdir -p "$target"; return; fi
  fi
  migrate_config_home "$target" "${@:2}"
}

migrate_config_home() (
  local target="$1" entry backup stage managed original="" parent link relative destination
  shift
  if [ -d "$target" ]; then
    original=$(realpath "$target") || return 1
    parent=$(realpath "$(dirname "$target")") || return 1
    # 親や祖先への誤リンクでは、作業用フォルダーを含む上位の内容をコピーしない。
    case "$parent/" in "${original%/}/"*) original="" ;; esac
  fi
  stage=$(mktemp -d "$target.setup.XXXXXX") || return 1
  trap 'rm -rf -- "$stage"' EXIT
  shopt -s dotglob nullglob
  if [ -n "$original" ]; then
    for entry in "$target"/*; do
      for managed in "$@"; do
        [ "${entry##*/}" = "$managed" ] && continue 2
      done
      cp -a -- "$entry" "$stage/" || return 1
    done
    while IFS= read -r -d '' link; do
      destination=$(readlink "$link") || return 1
      case "$destination" in /* | [A-Za-z]:*) continue ;; esac
      relative=${link#"$stage"/}
      destination=$(realpath "$original/$relative") || continue
      case "$destination" in "$original" | "$original"/*) continue ;; esac
      rm -- "$link" && ln -s -- "$destination" "$link" || return 1
    done < <(find "$stage" -type l -print0)
  fi
  backup=$(backup_path "$target") || return 1
  if ! mv "$stage" "$target"; then
    mv "$backup" "$target"
    return 1
  fi
)

repair_windows_checkout_links() (
  set -o pipefail
  cd "$DOTDIR" || return 1
  git ls-files --stage -z -- codex claude opencode |
    while IFS= read -r -d '' record; do
      case "$record" in 120000\ *\ 0$'\t'*) ;; *) continue ;; esac
      path=${record#*$'\t'}
      oid=${record#* }
      oid=${oid%% *}
      [ -f "$path" ] && [ ! -L "$path" ] || continue
      [ "$(git hash-object --no-filters -- "$path")" = "$oid" ] || continue
      target=$(cat -- "$path") || return 1
      temporary="$path.setup-link.$$"
      ln -s -- "$target" "$temporary" || return 1
      if ! mv -fT -- "$temporary" "$path"; then
        rm -- "$temporary"
        return 1
      fi
    done
)

# 旧配備先に残る生成・管理 skill を共有プールへ引き継ぐ。リンク切替後の再取得・再生成に失敗しても、
# 使えていた本文を新しい参照先で読み続けられるようにする。対象は生成物の固定名と manifest 登録名であり、
# 実ディレクトリは移し、リンクは解決先を指す新しいリンクを作る。
migrate_generated_skills() {
  local old_link="$1" old_dir name resolved managed_names=""
  [ -e "$old_link" ] || return 0
  phys_dir "$old_link" || return 0
  old_dir="$PHYS_DIR"
  [ "$old_dir" -ef "$DOTDIR/agent-shared/skills" ] && return 0
  local names="herdr-core herdr-app terminal-browser synced" failed=0 migrate_tmp single_names=""
  if [ -f "$DOTDIR/agent-shared/managed-skills.tsv" ]; then
    # 片ホスト限定の登録は共有プールへ移さない。既存の配備範囲を保ったまま旧配置に残す。
    while IFS=$'\t' read -r name _ _ record_targets _; do
      case "$name" in '' | \#*) continue ;; esac
      if [ "$record_targets" = "claude,codex" ]; then
        names="$names $name"
        managed_names="$managed_names $name"
      else
        single_names="$single_names $name"
      fi
    done <"$DOTDIR/agent-shared/managed-skills.tsv"
  fi
  for name in $names; do
    case " $single_names " in *" $name "*) continue ;; esac
    [ -e "$old_dir/$name" ] || [ -L "$old_dir/$name" ] || continue
    [ ! -e "$DOTDIR/agent-shared/skills/$name" ] || continue
    # 管理対象の名前は、管理マーカーのあるコピーだけをプールへ移す (中断した fork を共有しない)。
    case " $managed_names " in
      *" $name "*)
        if [ -L "$old_dir/$name" ]; then
          resolved="$(cd "$old_dir/$name" 2>/dev/null && pwd -P)" || continue
          [ -f "$resolved/.dotfiles-managed-skill" ] || [ -f "$old_dir/$name/.dotfiles-managed-skill" ] || continue
        else
          [ -f "$old_dir/$name/.dotfiles-managed-skill" ] || continue
        fi
        ;;
    esac
    case "$name" in
      herdr-core | herdr-app)
        if [ -L "$old_dir/$name" ]; then
          resolved="$(cd "$old_dir/$name" 2>/dev/null && pwd -P)" || continue
          is_managed_or_generated_copy "$resolved" "$name" || continue
        else
          is_managed_or_generated_copy "$old_dir/$name" || continue
        fi
        ;;
    esac
    if [ -L "$old_dir/$name" ]; then
      resolved="$(cd "$old_dir/$name" 2>/dev/null && pwd -P)" || continue
      case " $managed_names " in
        *" $name "*)
          # 管理対象のリンクは一時コピーを経て実体化する。失敗時は残骸を残さず、呼び出し側は切替を止める。
          migrate_tmp="$(mktemp -d "$DOTDIR/agent-shared/skills/.migrate-$name.XXXXXX")" || return 1
          if cp -R "$resolved/." "$migrate_tmp/" && mv "$migrate_tmp" "$DOTDIR/agent-shared/skills/$name"; then
            :
          else
            rm -rf "$migrate_tmp"
            echo "setup.sh: could not migrate $old_dir/$name; aborting skills link switch"
            return 1
          fi
          ;;
        *)
          ln -s "$resolved" "$DOTDIR/agent-shared/skills/$name" || failed=1
          ;;
      esac
    else
      # 一時コピーが完了するまで旧配置を残す。失敗時は切替を止め、元の参照先から読み続けられる。
      migrate_tmp="$(mktemp -d "$DOTDIR/agent-shared/skills/.migrate-$name.XXXXXX")" || return 1
      if cp -R "$old_dir/$name/." "$migrate_tmp/" 2>/dev/null && mv "$migrate_tmp" "$DOTDIR/agent-shared/skills/$name"; then
        :
      else
        rm -rf "$migrate_tmp"
        echo "setup.sh: could not migrate $old_dir/$name; aborting skills link switch"
        return 1
      fi
    fi
  done
  return $failed
}

# リンク先を存在しなくても解決できる形で返す (macOS の realpath は切れたリンクで失敗するため)。
# 実ディレクトリのパスを PHYS_DIR に入れる。コマンド置換の subshell は Windows で遅いため、現在のシェルで cd して戻る。
phys_dir() {
  local here="$PWD"
  PHYS_DIR=
  cd -P -- "$1" 2>/dev/null || return 1
  PHYS_DIR="$PWD"
  # 元の場所が消えていても判定は変えない。
  cd -- "$here" 2>/dev/null || cd /
}

link_target_path() {
  # 結果は LINK_TARGET に入れる。コマンド置換を使うと Windows でプロセスの起動が増えるため。
  local target anc phys rest out here="$PWD"
  LINK_TARGET=
  target="$(readlink "$1" 2>/dev/null)" || return 1
  case "$target" in
    /*) : ;;
    *) target="${1%/*}/$target" ;;
  esac
  target="${target%/}"
  # 親だけを物理的に解決する。親が無い場合は字句のまま返す (旧配置へのリンク判定はこれで行う)。
  anc="${target%/*}"
  if cd -P -- "${anc:-/}" 2>/dev/null; then
    LINK_TARGET="${PWD%/}/${target##*/}"
    cd -- "$here" 2>/dev/null || cd /
    return 0
  fi
  # 親が消えている場合は、存在する祖先を物理解決し、残りを字句で正規化する。
  while [ -n "$anc" ] && [ ! -d "$anc" ]; do
    case "$anc" in */*) anc="${anc%/*}" ;; *) anc=. ;; esac
  done
  anc="${anc:-/}"
  cd -P -- "$anc" 2>/dev/null || return 1
  phys="$PWD"
  cd -- "$here" 2>/dev/null || cd /
  rest="${target#"$anc"/}"
  [ "$anc" = "/" ] && rest="${target#/}"
  # . を字句で畳む。Windows の Python は引数の /tmp などを C:/ 形式に変えるので使わない。
  # 消えた要素の後の .. は、その要素がリンクだった場合の行き先が分からないので解決しない。
  out="${phys%/}"
  local part
  # 単語分割を使うと * などが展開されるので、/ ごとに切り出す。
  while [ -n "$rest" ]; do
    part="${rest%%/*}"
    case "$rest" in */*) rest="${rest#*/}" ;; *) rest= ;; esac
    case "$part" in
      "" | .) ;;
      ..) return 1 ;;
      *) out="$out/$part" ;;
    esac
  done
  LINK_TARGET="${out:-/}"
}

# 管理対象 (マーカーあり) か、生成スクリプトが書いたコピーかを判定する。
# 生成コピーは本文に生成スクリプトの署名コメントが入る。同名の自作コピーはこれに当たらない。
is_managed_or_generated_copy() {
  local line expected="${2:-${1##*/}}"
  [ -f "$1/.dotfiles-managed-skill" ] && return 0
  case "$expected" in
    herdr-core | herdr-app)
      [ -f "$1/SKILL.md" ] || return 1
      while IFS= read -r line; do
        case "$line" in '<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/'"$expected"'.md を編集します。 -->') return 0 ;; esac
      done <"$1/SKILL.md"
      ;;
  esac
  return 1
}

is_single_host_record() {
  local manifest="$DOTDIR/agent-shared/managed-skills.tsv"
  [ -f "$manifest" ] || return 1
  awk -F '\t' -v n="$1" '$1 == n && $4 != "claude,codex" { found=1 } END { exit !found }' "$manifest"
}

has_existing_farm_copies() {
  local entry resolved_dir
  [ -e "$1" ] || return 1
  resolved_dir="$(cd "$1" 2>/dev/null && pwd -P)" || return 1
  [ "$resolved_dir" != "$(cd "$DOTDIR/agent-shared/skills" 2>/dev/null && pwd -P)" ] || return 1
  for entry in "$resolved_dir"/*/; do
    entry="${entry%/}"
    if [ -L "$entry" ]; then
      [ "$entry" -ef "$DOTDIR/agent-shared/skills/${entry##*/}" ] && continue
      [ -f "$entry/SKILL.md" ] && return 0
      continue
    fi
    [ -d "$entry" ] && [ -f "$entry/SKILL.md" ] || continue
    # マーカーの無い fork と自作コピーだけを維持条件にする。
    is_managed_or_generated_copy "$entry" && continue
    return 0
  done
  return 1
}

can_replace_skill_link() {
  if [ -e "$1" ]; then
    [ "$1" -ef "$2/${1##*/}" ]
  else
    link_target_path "$1" || return 1
    case "$LINK_TARGET" in
      */"$3/skills/${1##*/}" | */"agent-shared/skills/${1##*/}") return 0 ;;
      *) return 1 ;;
    esac
  fi
}

setup_single_host_farm() {
  local home_skills="$1" host="$2" manifest="$DOTDIR/agent-shared/managed-skills.tsv"
  local moved=() original
  local name _repo _selector targets entry entry_resolved pool_phys backup backup_n old_shared="" old_home_phys="" resolved farm_resolved
  [ -f "$manifest" ] || return 1
  pool_phys="$(cd "$DOTDIR/agent-shared/skills" && pwd -P)" || return 0
  if [ -e "$HOME/.agent-shared/skills" ]; then
    old_shared="$(cd "$HOME/.agent-shared/skills" 2>/dev/null && pwd -P)" || old_shared=""
  fi
  if [ -e "$home_skills" ]; then
    old_home_phys="$(cd "$home_skills" 2>/dev/null && pwd -P)" || old_home_phys=""
  fi
  if [ -L "$home_skills" ]; then
    backup="$home_skills.back"
    backup_n=1
    while [ -e "$backup" ] || [ -L "$backup" ]; do
      backup="$home_skills.back.$backup_n"
      backup_n=$((backup_n + 1))
    done
    mv "$home_skills" "$backup" || return 1
  fi
  mkdir -p "$home_skills" || return 1
  # プールから消えた skill への古いリンクを掃除し、新しい skill のリンクを足す。
  # 自分で作った別名リンク (名前と解決先の basename が違う) は掃除しない。
  for entry in "$home_skills"/*; do
    # 下の処理は切れたリンクだけが対象なので、解決できるリンクは読まない。
    [ -L "$entry" ] && [ ! -e "$entry" ] || continue
    link_target_path "$entry" || continue
    entry_resolved="$LINK_TARGET"
    case "$entry_resolved" in
      "$pool_phys"/*)
        [ "$entry_resolved" = "$pool_phys/${entry##*/}" ] &&
          [ ! -e "$entry" ] && rm -f "$entry"
        ;;
      "$DOTDIR/claude/skills"/* | "$DOTDIR/codex/skills"/*)
        # 移行で切れた旧配置への同名リンクは、プールへのリンクに付け替える。
        if [ ! -e "$entry" ] && [ "${entry_resolved##*/}" = "${entry##*/}" ] && [ -e "$pool_phys/${entry##*/}" ]; then
          rm -f "$entry" && ln -s "$pool_phys/${entry##*/}" "$entry"
        fi
        ;;
    esac
  done
  for entry in "$DOTDIR/agent-shared/skills"/*; do
    { [ -e "$entry" ] || [ -L "$entry" ]; } || continue
    [ -e "$home_skills/${entry##*/}" ] || [ -L "$home_skills/${entry##*/}" ] ||
      ln -s "$entry" "$home_skills/${entry##*/}" || return 1
  done
  # 移行済みの管理・生成コピーはプールへのリンクに切り替える (同期が届くようにする)。
  # マーカーの無い fork や自作コピーは実ディレクトリのまま残し、そのホストから読み続ける。
  # 退避先は配備先の外 ($home_skills.back.d) に置き、探索対象に残さない。
  for entry in "$home_skills"/*; do
    [ -d "$entry" ] && [ ! -L "$entry" ] || continue
    name="${entry##*/}"
    [ -e "$pool_phys/$name" ] || continue
    is_single_host_record "$name" && continue
    is_managed_or_generated_copy "$entry" || continue
    mkdir -p "$home_skills.back.d" || return 1
    backup="$home_skills.back.d/$name"
    backup_n=1
    while [ -e "$backup" ] || [ -L "$backup" ]; do
      backup="$home_skills.back.d/$name.$backup_n"
      backup_n=$((backup_n + 1))
    done
    mv "$entry" "$backup" || return 1
    ln -s "$pool_phys/$name" "$entry" || return 1
  done
  while IFS=$'\t' read -r name _repo _selector targets _; do
    case "$name" in '' | \#*) continue ;; esac
    [ "$targets" = "$host" ] || continue
    # 対象ホストの旧配置にある本文だけを選ぶ (他ホストの fork をこちらへ移さない)。
    local source_dirs=() source_dir
    if [ "$host" = codex ]; then
      [ -n "$old_shared" ] && [ "$old_shared" != "$pool_phys" ] && source_dirs+=("$old_shared")
      source_dirs+=("$DOTDIR/codex/skills")
    else
      source_dirs+=("$DOTDIR/claude/skills")
    fi
    if [ -L "$home_skills/$name" ]; then
      farm_resolved="$(cd "$home_skills/$name" 2>/dev/null && pwd -P)" || farm_resolved=""
      [ "$farm_resolved" = "$pool_phys/$name" ] || continue
      # プールリンクを外した後、repo 収録コピーから配備する (無ければ同期で取得される)。
      rm -f "$home_skills/$name" || return 1
    elif [ -e "$home_skills/$name" ]; then
      continue
    fi
    for source_dir in "${source_dirs[@]}"; do
      if [ -d "$source_dir/$name" ] && [ ! -L "$source_dir/$name" ]; then
        case "$source_dir" in
          "$DOTDIR"/*)
            if [ -f "$source_dir/$name/.dotfiles-managed-skill" ] &&
              [ -z "$(git -C "$source_dir/$name" ls-files -- . || echo unknown)" ]; then
              mv "$source_dir/$name" "$home_skills/$name" || return 1
              moved+=("$source_dir/$name")
            else
              mkdir -p "$home_skills/$name" || return 1
              cp -R "$source_dir/$name/." "$home_skills/$name/" || return 1
            fi
            ;;
          *)
            mv "$source_dir/$name" "$home_skills/$name" || return 1
            moved+=("$source_dir/$name")
            ;;
        esac
        if [ -f "$source_dir/$name.skill-source" ]; then
          [ -L "$home_skills/$name.skill-source" ] && rm -f "$home_skills/$name.skill-source"
          if [ ! -e "$home_skills/$name.skill-source" ]; then
            case "$source_dir" in
              "$DOTDIR"/*) cp "$source_dir/$name.skill-source" "$home_skills/$name.skill-source" || return 1 ;;
              *) mv "$source_dir/$name.skill-source" "$home_skills/$name.skill-source" || return 1 ;;
            esac
          fi
        fi
        break
      fi
    done
  done <"$manifest"
  local legacy_sources=() legacy_dir
  [ -n "$old_home_phys" ] && [ "$old_home_phys" != "$pool_phys" ] && legacy_sources+=("$old_home_phys")
  if [ "$host" = codex ]; then
    [ -n "$old_shared" ] && [ "$old_shared" != "$pool_phys" ] && legacy_sources+=("$old_shared")
    legacy_sources+=("$DOTDIR/codex/skills")
  else
    legacy_sources+=("$DOTDIR/claude/skills")
  fi
  for legacy_dir in "${legacy_sources[@]}"; do
    for entry in "$legacy_dir"/*; do
      if [ -L "$entry" ]; then
        # 既に自前のリンクが置かれている場合はそちらを優先し、プールへのリンクだけを置き換える。
        if phys_dir "$entry"; then
          resolved="$PHYS_DIR"
          [ "$entry" -ef "$pool_phys/${entry##*/}" ] && continue
        else
          link_target_path "$entry" || continue
          resolved="$LINK_TARGET"
          for original in "${moved[@]}"; do
            if [ "$resolved" = "$original" ]; then
              resolved="$home_skills/${original##*/}"
              if [ "$legacy_dir" -ef "$home_skills" ] && [ -f "$resolved/SKILL.md" ]; then
                ln -sfn "$resolved" "$entry" || return 1
              fi
              break
            fi
          done
        fi
        [ -f "$resolved/SKILL.md" ] || continue
        name="${entry##*/}"
        if [ -L "$home_skills/$name" ]; then
          can_replace_skill_link "$home_skills/$name" "$pool_phys" "$host" || continue
          rm -f "$home_skills/$name" || return 1
        elif [ -e "$home_skills/$name" ]; then
          continue
        fi
        if [ "${resolved%/*}" = "$legacy_dir" ] && [ "${resolved##*/}" != "$name" ]; then
          resolved="$home_skills/${resolved##*/}"
        fi
        ln -s "$resolved" "$home_skills/$name" || return 1
        continue
      fi
      [ -d "$entry" ] && [ ! -L "$entry" ] && [ -f "$entry/SKILL.md" ] || continue
      name="${entry##*/}"
      # 同名の共有版があっても、その CLI 専用の fork と自作版を優先する。
      if [ -e "$pool_phys/$name" ] && is_managed_or_generated_copy "$entry"; then
        continue
      fi
      if [ -L "$home_skills/$name" ]; then
        can_replace_skill_link "$home_skills/$name" "$pool_phys" "$host" || continue
        rm -f "$home_skills/$name" || return 1
      elif [ -e "$home_skills/$name" ]; then
        continue
      fi
      case "$legacy_dir" in
        "$DOTDIR"/*)
          if git -C "$entry" ls-files --error-unmatch -- SKILL.md >/dev/null 2>&1; then
            ln -s "$entry" "$home_skills/$name" || return 1
          else
            mkdir -p "$home_skills/$name" || return 1
            cp -R "$entry/." "$home_skills/$name/" || return 1
          fi
          ;;
        *) mv "$entry" "$home_skills/$name" || return 1 ;;
      esac
      if [ -f "$legacy_dir/$name.skill-source" ]; then
        if [ -L "$home_skills/$name.skill-source" ]; then
          rm -f "$home_skills/$name.skill-source" || return 1
        fi
        if [ ! -e "$home_skills/$name.skill-source" ]; then
          case "$legacy_dir" in
            "$DOTDIR"/*) cp "$legacy_dir/$name.skill-source" "$home_skills/$name.skill-source" || return 1 ;;
            *) mv "$legacy_dir/$name.skill-source" "$home_skills/$name.skill-source" || return 1 ;;
          esac
        fi
      fi
    done
  done
}

has_legacy_host_copies() {
  local entry resolved
  [ -d "$1" ] || return 1
  for entry in "$1"/*/; do
    entry="${entry%/}"
    if [ -L "$entry" ]; then
      resolved="$(cd "$entry" 2>/dev/null && pwd -P)" || continue
      [ -f "$resolved/SKILL.md" ] || continue
      [ "$entry" -ef "$DOTDIR/agent-shared/skills/${entry##*/}" ] || return 0
      continue
    fi
    [ -d "$entry" ] && [ -f "$entry/SKILL.md" ] || continue
    is_managed_or_generated_copy "$entry" || return 0
    [ -e "$DOTDIR/agent-shared/skills/${entry##*/}" ] || return 0
  done
  return 1
}

has_single_host_record() {
  local manifest="$DOTDIR/agent-shared/managed-skills.tsv"
  [ -f "$manifest" ] || return 1
  awk -F '\t' -v host="$1" '$4 == host { found=1 } END { exit !found }' "$manifest"
}

ensure_skills_home() {
  local home_skills="$1" host="$2" shared="$DOTDIR/agent-shared/skills"
  migrate_generated_skills "$home_skills" || return 1
  if has_single_host_record "$host" || has_legacy_host_copies "$DOTDIR/$host/skills" ||
    has_existing_farm_copies "$home_skills"; then
    setup_single_host_farm "$home_skills" "$host"
    return
  fi
  if [ "$host" = codex ] && [ ! -L "$home_skills" ] &&
    [ -d "$home_skills/.system" ] && [ ! -L "$home_skills/.system" ] &&
    [ ! -e "$shared/.system" ] && [ ! -L "$shared/.system" ]; then
    mv "$home_skills/.system" "$shared/.system" || return 1
    link_agent_path "$shared" "$home_skills" -d && return 0
    mv "$shared/.system" "$home_skills/.system"
    return 1
  fi
  link_agent_path "$shared" "$home_skills" -d
}

archive_legacy_unslop() {
  local old="$1" tracked special
  [ -d "$old" ] && [ ! -L "$old" ] || return 0
  [ ! -L "$DOTDIR/agent-shared" ] && [ ! -L "$DOTDIR/agent-shared/skills" ] || return 0
  [ ! -e "$old/SKILL.md" ] && [ ! -L "$old/SKILL.md" ] || return 0
  [ ! -e "$old/.dotfiles-managed-skill" ] && [ ! -L "$old/.dotfiles-managed-skill" ] || return 0
  tracked=$(git -C "$DOTDIR" ls-files -- agent-shared/skills/unslop) || return 1
  special=$(find "$old" \( -name .git -o \! -type d \! -type f \) -print) || return 1
  [ -z "$tracked$special" ] || return 0
  backup_path "$old" "$HOME/.agent-shared/unslop.back" >/dev/null
}

archive_duplicate_skills() {
  local manifest="$DOTDIR/agent-shared/managed-skills.tsv" name targets host shared old tracked special link backup
  [ -f "$manifest" ] && dotdir_is_git || return 0
  while IFS=$'\t' read -r name _ _ targets _; do
    [ "$targets" = "claude,codex" ] || continue
    case "$name" in '' | *[!a-z0-9-]* | -*) continue ;; esac
    shared="$DOTDIR/agent-shared/skills/$name"
    if [ "$name" = unslop ]; then
      archive_legacy_unslop "$shared" || return 1
    fi
    [ -f "$shared/.dotfiles-managed-skill" ] && [ -f "$shared/SKILL.md" ] || continue
    [ "$HOME/.claude/skills/$name" -ef "$shared" ] && [ "$HOME/.codex/skills/$name" -ef "$shared" ] || continue
    [ "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/$name" -ef "$shared" ] || continue
    for host in claude codex; do
      old="$DOTDIR/$host/skills/$name"
      [ -f "$old/.dotfiles-managed-skill" ] && [ ! "$old" -ef "$shared" ] || continue
      [ ! -L "$DOTDIR/$host" ] && [ ! -L "$DOTDIR/$host/skills" ] || continue
      tracked=$(git -C "$DOTDIR" ls-files -- "$host/skills/$name") || return 1
      [ -z "$tracked" ] || continue
      special=$(find "$old" "$shared" \( -name .git -o \! -type d \! -type f \) -print) || continue
      [ -z "$special" ] || continue
      diff -rq "$old" "$shared" >/dev/null || continue
      for link in "$DOTDIR"/{agent-shared,claude,codex,opencode}/skills/* \
        "$HOME"/.{agents,claude,codex}/skills/* "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"/skills/*; do
        if [ -L "$link" ] && [ "$link" -ef "$old" ]; then continue 2; fi
      done
      backup="$HOME/.$host/skills.back.d"
      mkdir -p "$backup" || return 1
      backup_path "$old" "$backup/legacy-$name" >/dev/null || return 1
    done
  done <"$manifest"
}

# 毎回の setup で同じ設定を書き直すと git の起動が増える。値が同じなら書かない。
DOTDIR_GIT_CHECKED=0
DOTDIR_IS_GIT=1
DOTDIR_LOCAL_CONFIG=
dotdir_is_git() {
  if [ "$DOTDIR_GIT_CHECKED" = 0 ]; then
    DOTDIR_GIT_CHECKED=1
    if git -C "$DOTDIR" rev-parse --git-dir >/dev/null 2>&1; then
      DOTDIR_IS_GIT=0
      DOTDIR_LOCAL_CONFIG=$'\n'"$(git -C "$DOTDIR" config --local --list 2>/dev/null)"$'\n'
    fi
  fi
  return "$DOTDIR_IS_GIT"
}

set_local_git_config() {
  dotdir_is_git || return 1
  case "$DOTDIR_LOCAL_CONFIG" in *$'\n'"$1=$2"$'\n'*) return 0 ;; esac
  git -C "$DOTDIR" config --local "$1" "$2"
}

configure_codex_config_filter() {
  if ! dotdir_is_git; then
    echo "setup.sh: $DOTDIR is not a Git checkout; skip Codex config filter"
    return
  fi

  set_local_git_config filter.codex-config.clean \
    "bash agent-shared/bin/clean-codex-config.sh" &&
    # smudge のスクリプトが無い古い commit を checkout しても止まらないよう、無ければそのまま出す。
    set_local_git_config filter.codex-config.smudge \
      "[ -f agent-shared/bin/smudge-codex-config.sh ] && exec bash agent-shared/bin/smudge-codex-config.sh || exec cat" &&
    set_local_git_config filter.codex-config.required true ||
    echo "setup.sh: could not configure Codex config filter"
}


configure_claude_settings_filter() {
  if ! dotdir_is_git; then
    echo "setup.sh: $DOTDIR is not a Git checkout; skip Claude settings filter"
    return
  fi

  set_local_git_config filter.claude-settings.clean     "python3 agent-shared/bin/clean-claude-settings.py" &&
    # smudge のスクリプトが無い古い commit を checkout しても止まらないよう、無ければそのまま出す。
    set_local_git_config filter.claude-settings.smudge       "[ -f agent-shared/bin/smudge-claude-settings.py ] && exec python3 agent-shared/bin/smudge-claude-settings.py || exec cat" &&
    set_local_git_config filter.claude-settings.required true ||
    echo "setup.sh: could not configure Claude settings filter"
}

configure_antigravity_settings_filter() {
  set_local_git_config filter.antigravity-settings.clean \
    "bash agent-shared/bin/clean-antigravity-settings.sh" &&
    set_local_git_config filter.antigravity-settings.smudge \
      "bash agent-shared/bin/smudge-antigravity-settings.sh" &&
    set_local_git_config filter.antigravity-settings.required true
}

unlink_retired_dir() {
  [ -L "$1" ] && [ ! -e "$1" ] || return 0
  # 行き先を決められないリンクは利用者のものとして残す。
  link_target_path "$1" || return 0
  if [ "$LINK_TARGET" = "$2" ]; then unlink "$1"; fi
}

# Environment
os_name="$(uname -s)"
case "$os_name" in
MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;;
esac

if [ -d /.jbdevcontainer ]; then
  XDG_CONFIG_HOME=/.jbdevcontainer/config
elif [ -z "${XDG_CONFIG_HOME:-}" ]; then
  XDG_CONFIG_HOME="$HOME/.config"
fi
[ -d "$XDG_CONFIG_HOME" ] || prepare_config_home "$XDG_CONFIG_HOME" || exit 1

DOTDIR="$(cd "$(dirname "$0")" && pwd -P)"
case "$os_name" in
MINGW* | MSYS*)
  if [ -e "$DOTDIR/.git" ]; then repair_windows_checkout_links || exit 1; fi
  ;;
esac
export GIT_SSH="${GIT_SSH:-$DOTDIR/agent-shared/bin/setup-ssh}"

# Shells
link_agent_path "$DOTDIR/fish" "$XDG_CONFIG_HOME/fish" || exit 1

shared_instructions="$DOTDIR/agent-shared/AGENTS.md"

prepare_config_home "$XDG_CONFIG_HOME/opencode" opencode.json skills agent AGENTS.md plugin || exit 1
link_agent_path "$DOTDIR/opencode/opencode.json" "$XDG_CONFIG_HOME/opencode/opencode.json" -f || exit 1
link_agent_path "$DOTDIR/opencode/skills" "$XDG_CONFIG_HOME/opencode/skills" -d || exit 1
link_agent_path "$DOTDIR/opencode/agent" "$XDG_CONFIG_HOME/opencode/agent" -d || exit 1
if link_target_path "$XDG_CONFIG_HOME/opencode/kata" && [ "$LINK_TARGET" = "$DOTDIR/agent-shared/kata/dist/opencode" ]; then
  unlink "$XDG_CONFIG_HOME/opencode/kata" || exit 1
fi
link_agent_path "$shared_instructions" "$XDG_CONFIG_HOME/opencode/AGENTS.md" -f || exit 1
link_agent_path "$DOTDIR/opencode/plugin" "$XDG_CONFIG_HOME/opencode/plugin" -d || exit 1
for dir in commands themes; do
  unlink_retired_dir "$XDG_CONFIG_HOME/opencode/$dir" "$DOTDIR/opencode/$dir" || exit 1
done

prepare_config_home "$XDG_CONFIG_HOME/nushell" config.nu env.nu || exit 1
link_agent_path "$DOTDIR/nushell/config.nu" "$XDG_CONFIG_HOME/nushell/config.nu" -f || exit 1
link_agent_path "$DOTDIR/nushell/env.nu" "$XDG_CONFIG_HOME/nushell/env.nu" -f || exit 1

# Editors
for dir in nvim helix; do
  link_agent_path "$DOTDIR/$dir" "$XDG_CONFIG_HOME/$dir" || exit 1
done

for file in .vimrc .gvimrc; do
  link_agent_path "$DOTDIR/$file" "$HOME/$file" -f || exit 1
done

if [ "${REMOTE_CONTAINERS:-}" != true ]; then
  emacs_dir="$(dirname "$DOTDIR")/emacs"
  if ! git -C "$emacs_dir" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$(dirname "$DOTDIR")" clone git@github.com:shishi/emacs.git ||
      echo "setup.sh: could not clone emacs; rerun setup.sh"
  fi
  if git -C "$emacs_dir" rev-parse --verify HEAD >/dev/null 2>&1; then
    link_agent_path "$emacs_dir" "$HOME/.emacs.d" || exit 1
  fi
fi

# Terminals
if [ "${REMOTE_CONTAINERS:-}" != true ]; then
  link_agent_path "$DOTDIR/wezterm" "$XDG_CONFIG_HOME/wezterm" || exit 1
  case "$os_name" in
  Darwin | Linux) link_agent_path "$DOTDIR/ghostty" "$XDG_CONFIG_HOME/ghostty" || exit 1 ;;
  MINGW* | MSYS*)
    noctty_config_dir="$(cygpath -u "$LOCALAPPDATA")/noctty"
    prepare_config_home "$noctty_config_dir" config.ghostty config.shared.ghostty || exit 1
    link_agent_path "$DOTDIR/ghostty/config.windows.ghostty" "$noctty_config_dir/config.ghostty" -f || exit 1
    link_agent_path "$DOTDIR/ghostty/config.shared.ghostty" "$noctty_config_dir/config.shared.ghostty" -f || exit 1
    ;;
  esac
fi

# herdr-core reads %APPDATA% on Windows and $XDG_CONFIG_HOME elsewhere.
case "$os_name" in
MINGW* | MSYS*)
  herdr_config_root="$(cygpath -u "$APPDATA")"
  herdr_config_os=windows
  ;;
*)
  herdr_config_root="$XDG_CONFIG_HOME"
  herdr_config_os=unix
  ;;
esac
prepare_config_home "$herdr_config_root/herdr-core" config.toml || exit 1
link_agent_path "$DOTDIR/herdr-core/config.$herdr_config_os.toml" "$herdr_config_root/herdr-core/config.toml" -f || exit 1

# On Linux the core runs as a transient user unit named hc-serve-<id>; systemd
# applies a drop-in for that name prefix to each of them.
if [ "$os_name" = Linux ] && command -v systemctl >/dev/null 2>&1; then
  herdr_serve_dropin="$XDG_CONFIG_HOME/systemd/user/hc-serve-.service.d"
  for dir in "$XDG_CONFIG_HOME/systemd" "$XDG_CONFIG_HOME/systemd/user" "$herdr_serve_dropin"; do
    prepare_config_home "$dir" || exit 1
  done
  link_agent_path "$DOTDIR/herdr-core/hc-serve.herdr-env.conf" "$herdr_serve_dropin/herdr-env.conf" -f || exit 1
  systemctl --user daemon-reload ||
    echo "setup.sh: systemd user manager not reloaded; the Herdr Core drop-in applies after the next login"
fi

# Herdr app keeps its own state in the same folder, so link individual files.
# Each OS starts from the app's own defaults (Cmd-based on macOS); the Ctrl+;
# chords for navigating panes, tabs, spaces and agents are the same on every OS.
# Package managers may move the app home with HERDR_APP_HOME (Scoop does).
case "$os_name" in
Darwin) herdr_app_os=macos ;;
Linux) herdr_app_os=linux ;;
MINGW* | MSYS*) herdr_app_os=windows ;;
*) herdr_app_os= ;;
esac
if [ -n "${HERDR_APP_HOME:-}" ]; then
  case "$os_name" in
  MINGW* | MSYS*) herdr_app_home="$(cygpath -u "$HERDR_APP_HOME")" ;;
  *) herdr_app_home="$HERDR_APP_HOME" ;;
  esac
else
  herdr_app_home="$XDG_CONFIG_HOME/herdr-app"
fi
if dotdir_is_git; then
  set_local_git_config filter.herdr-settings.clean 'python3 herdr-app/settings-filter.py clean %f' &&
    set_local_git_config filter.herdr-settings.smudge '[ ! -f herdr-app/settings-filter.py ] && exec cat || exec python3 herdr-app/settings-filter.py smudge %f' &&
    set_local_git_config filter.herdr-settings.required true || exit 1
fi
install_herdr_app_files() {
  local dest="$1" mod settings_source="$DOTDIR/herdr-app/settings.$herdr_app_os.json"
  if [ -n "$herdr_app_os" ] && [ -f "$settings_source" ]; then
    prepare_config_home "$dest" keys.json settings.json || return 1
    link_agent_path "$settings_source" "$dest/settings.json" -f || return 1
  else
    prepare_config_home "$dest" keys.json || return 1
  fi
  if [ "$herdr_config_os" = windows ]; then
    prepare_config_home "$dest/mods" || return 1
    for mod in launch-codex launch-claude launch-agy; do
      prepare_config_home "$dest/mods/$mod" main.js mod.json || return 1
      link_agent_path "$DOTDIR/herdr-app/mods/launch-agent.js" "$dest/mods/$mod/main.js" -f || return 1
      link_agent_path "$DOTDIR/herdr-app/mods/$mod/mod.json" "$dest/mods/$mod/mod.json" -f || return 1
    done
  fi
  link_agent_path "$DOTDIR/herdr-app/keys.${herdr_app_os:-windows}.json" "$dest/keys.json" -f
}

herdr_persist=
# After an in-app update Scoop's current/data can be a separate directory.
# Scoop reattaches persist/herdr-app/data on its next package update.
if [ "$herdr_config_os" = windows ]; then
  herdr_app_home="${herdr_app_home%/}"
  case "$herdr_app_home" in
  */apps/herdr-app/current/data)
    herdr_persist="${herdr_app_home%/apps/herdr-app/current/data}/persist/herdr-app/data"
    if [ -L "$herdr_app_home" ] && link_target_path "$herdr_app_home" && [ "$LINK_TARGET" = "$herdr_persist" ]; then
      herdr_app_home="$herdr_persist"
      herdr_persist=
    elif [ ! -d "$herdr_persist" ]; then
      herdr_persist=
    fi
    ;;
  esac
fi

install_herdr_app_files "$herdr_app_home" || exit 1
if [ -n "$herdr_persist" ]; then
  install_herdr_app_files "$herdr_persist" || exit 1
fi

# Herdr's terminal takes Ctrl+J before macSKK sees it, so the skk-kana mod
# selects the hiragana mode instead (docs/herdr-app.md). Herdr writes its own
# files into the mod folder, so link the sources one by one.
if [ "$os_name" = Darwin ]; then
  herdr_skk_kana_src="$DOTDIR/herdr-app/mods/skk-kana"
  herdr_skk_kana="$herdr_app_home/mods/skk-kana"
  prepare_config_home "$herdr_app_home/mods" || exit 1
  prepare_config_home "$herdr_skk_kana" main.js mod.json select-input-source || exit 1
  link_agent_path "$herdr_skk_kana_src/main.js" "$herdr_skk_kana/main.js" -f || exit 1
  link_agent_path "$herdr_skk_kana_src/mod.json" "$herdr_skk_kana/mod.json" -f || exit 1
  if [ ! -x "$herdr_skk_kana/select-input-source" ] ||
    [ "$herdr_skk_kana_src/select-input-source.swift" -nt "$herdr_skk_kana/select-input-source" ]; then
    if command -v swiftc >/dev/null 2>&1; then
      swiftc -O -o "$herdr_skk_kana/select-input-source" "$herdr_skk_kana_src/select-input-source.swift" ||
        echo "setup.sh: skk-kana helper build failed"
    else
      echo "setup.sh: swiftc not found, skk-kana helper not built"
    fi
  fi
fi

prepare_config_home "$XDG_CONFIG_HOME/hunk" config.toml || exit 1
link_agent_path "$DOTDIR/hunk/config.toml" "$XDG_CONFIG_HOME/hunk/config.toml" -f || exit 1

install_git_config() (
  local source="$1" target="$HOME/.gitconfig" shared="$HOME/.gitconfig.dotfiles"
  link_lock=
  [ ! -d "$target" ] || return 1
  link_agent_path "$source" "$shared" -f || exit 1
  if [ -f "$target" ] && [ ! -L "$target" ] &&
    git config --file "$target" --fixed-value --get include.path '~/.gitconfig.dotfiles' >/dev/null; then
    exit 0
  fi
  stage="$target.lock"
  (umask 077; set -C; : >"$stage") || exit 1
  trap 'rm -f "$stage"; if [ -n "$link_lock" ]; then rm -f "$link_lock"; fi' EXIT
  if [ -L "$target" ] && [ -f "$target" ]; then
    local resolved
    resolved=$(realpath "$target") || exit 1
    if [ -w "${resolved%/*}" ]; then
      (umask 077; set -C; : >"$resolved.lock") || exit 1
      link_lock="$resolved.lock"
    fi
  fi
  git config --file "$stage" include.path '~/.gitconfig.dotfiles' || exit 1
  if [ -f "$target" ] && [ ! "$target" -ef "$source" ]; then
    LC_ALL=C sed $'1s/^\357\273\277//' "$target" >>"$stage" || exit 1
  fi
  git config --file "$stage" --includes --list >/dev/null || exit 1
  if [ -L "$target" ] && [ ! "$target" -ef "$source" ]; then
    backup_path "$target" >/dev/null || exit 1
  fi
  mv -f "$stage" "$target" || exit 1
  trap - EXIT
  if [ -n "$link_lock" ]; then rm -f "$link_lock"; fi
)

# Git and package tools
case "$os_name" in
Darwin)
  install_git_config "$DOTDIR/.gitconfig.mac" || exit 1
  link_agent_path "$DOTDIR/Brewfile" "$HOME/Brewfile" -f || exit 1
  ;;
Linux) install_git_config "$DOTDIR/.gitconfig.linux" || exit 1 ;;
MINGW* | MSYS*) install_git_config "$DOTDIR/.gitconfig.win" || exit 1 ;;
esac

link_agent_path "$DOTDIR/.gitignore.global" "$HOME/.gitignore" -f || exit 1

for file in .gemrc .rspec .pryrc .npmrc; do
  link_agent_path "$DOTDIR/$file" "$HOME/$file" -f || exit 1
done

# Agent homes and shared memory
# Claude は設定ファイルと管理対象ディレクトリだけを個別にリンクし、実行時状態は実ディレクトリに残す。
# マウントされた ~/.claude の中にも同じリンクを張れる。
claude_files=(settings.json statusline.sh keybindings.json)
claude_dirs=(agents hooks rules)
codex_files=(config.toml hooks.json teachme-biz.config.toml g-dev.config.toml g-dev-design.config.toml g-dev-gokigen-super-express.config.toml g-dev-qa.config.toml)
codex_dirs=(agents)
prepare_config_home "$HOME/.claude" CLAUDE.md "${claude_files[@]}" "${claude_dirs[@]}" || exit 1
# 稼働中の Codex が使うロックと一時ファイルは新しいホームで作り直される。
prepare_config_home "$HOME/.codex" AGENTS.md "${codex_files[@]}" "${codex_dirs[@]}" \
  .sqlite-maintenance.lock thread-writer-locks tmp || exit 1
shared_dirs=(bin hooks)
if [ "$HOME/.agent-shared/skills" -ef "$DOTDIR/agent-shared/skills" ]; then
  shared_dirs+=(skills)
fi
prepare_config_home "$HOME/.agent-shared" "${shared_dirs[@]}" || exit 1
link_agent_path "$shared_instructions" "$HOME/.claude/CLAUDE.md" -f || exit 1
for file in "${claude_files[@]}"; do
  link_agent_path "$DOTDIR/claude/$file" "$HOME/.claude/$file" -f || exit 1
done
for dir in "${claude_dirs[@]}"; do
  link_agent_path "$DOTDIR/claude/$dir" "$HOME/.claude/$dir" -d || exit 1
done
for dir in commands output-styles; do
  unlink_retired_dir "$HOME/.claude/$dir" "$DOTDIR/claude/$dir" || exit 1
done
# 共有 skill の実体は agent-shared/skills に置く。Claude の skills はそこへの丸ごとリンクにする。
migrate_generated_skills "$HOME/.claude/skills" || exit 1
migrate_generated_skills "$HOME/.codex/skills" || exit 1
migrate_generated_skills "$HOME/.agent-shared/skills" || exit 1
ensure_skills_home "$HOME/.claude/skills" claude || exit 1
if [ -n "${CLAUDE_CONFIG_DIR:-}" ] && [ ! "$CLAUDE_CONFIG_DIR" -ef "$HOME/.claude" ]; then
  ensure_skills_home "$CLAUDE_CONFIG_DIR/skills" claude || exit 1
fi

configure_codex_config_filter
configure_claude_settings_filter
if dotdir_is_git; then
  (cd "$DOTDIR" && bash agent-shared/bin/install-dotfiles-hooks.sh) || {
    echo "setup.sh: dotfiles commit hook installation failed" >&2
    exit 1
  }
fi
link_agent_path "$shared_instructions" "$HOME/.codex/AGENTS.md" -f || exit 1
for file in "${codex_files[@]}"; do
  link_agent_path "$DOTDIR/codex/$file" "$HOME/.codex/$file" -f || exit 1
done
for dir in "${codex_dirs[@]}"; do
  link_agent_path "$DOTDIR/codex/$dir" "$HOME/.codex/$dir" -d || exit 1
done
ensure_skills_home "$HOME/.codex/skills" codex || exit 1
link_agent_path "$DOTDIR/agent-shared/skills" "$HOME/.agent-shared/skills" || exit 1
link_agent_path "$DOTDIR/agent-shared/bin" "$HOME/.agent-shared/bin" || exit 1
link_agent_path "$DOTDIR/agent-shared/hooks" "$HOME/.agent-shared/hooks" || exit 1
for suffix in "" /skills; do
  dir="$HOME/.agents$suffix"
  if [ -L "$dir" ] && [ ! "$dir" -ef "$HOME/.agent-shared$suffix" ]; then
    prepare_config_home "$dir" || exit 1
  fi
done
archive_duplicate_skills || exit 1
bash "$DOTDIR/agent-shared/bin/managed-skills.sh" sync ||
  echo "setup.sh: managed skill sync failed"
bash "$DOTDIR/agent-shared/bin/herdr-skills.sh" sync ||
  echo "setup.sh: Herdr skill generation failed"

# 旧名 ~/.agents は互換 symlink に置き換える。実ディレクトリのまま残る場合は skills だけ共有実体へ配備し、他のファイルは保持する。
# pull 済みで setup 未実行のセッションが旧 path の hook 参照で壊れないようにする
link_agents_compat_entries() {
  if [ -d "$HOME/.agents/skills" ] && [ ! -L "$HOME/.agents/skills" ]; then
    # 実ディレクトリのローカル skill を残したまま、プールの skill を個別リンクで足す。
    local entry compat_name compat_backup compat_n compat_resolved compat_target
    for entry in "$HOME/.agent-shared/skills"/*; do
      { [ -e "$entry" ] || [ -L "$entry" ]; } || continue
      [ -e "$HOME/.agents/skills/${entry##*/}" ] || [ -L "$HOME/.agents/skills/${entry##*/}" ] ||
        ln -s "$entry" "$HOME/.agents/skills/${entry##*/}" ||
        echo "setup.sh: could not link $HOME/.agents/skills/${entry##*/}; skip"
    done
    # 移行済みの管理・生成コピーは退避してプールリンクに切り替える。fork と自作は残す。
    for entry in "$HOME/.agents/skills"/*; do
      if [ -L "$entry" ]; then
        compat_name="${entry##*/}"
        [ -e "$HOME/.agent-shared/skills/$compat_name" ] || continue
        is_single_host_record "$compat_name" && continue
        if [ ! -e "$entry" ]; then
          # 移行で切れた旧配置への同名リンクはプールへ付け替える。
          link_target_path "$entry" || continue
          compat_target="$LINK_TARGET"
          [ "${compat_target##*/}" = "$compat_name" ] || continue
          case "$compat_target" in
            "$DOTDIR/claude/skills"/* | "$DOTDIR/codex/skills"/*)
              rm -f "$entry" &&
                ln -s "$HOME/.agent-shared/skills/$compat_name" "$entry" ||
                echo "setup.sh: could not convert $entry; skip"
              ;;
          esac
          continue
        fi
        compat_resolved="$(cd "$entry" 2>/dev/null && pwd -P)" || continue
        [ -f "$compat_resolved/SKILL.md" ] || continue
        is_managed_or_generated_copy "$compat_resolved" "$compat_name" || continue
        [ "$compat_resolved" = "$(cd "$HOME/.agent-shared/skills/$compat_name" 2>/dev/null && pwd -P)" ] && continue
        rm -f "$entry" &&
          ln -s "$HOME/.agent-shared/skills/$compat_name" "$entry" ||
          echo "setup.sh: could not convert $entry; skip"
        continue
      fi
      [ -d "$entry" ] && [ ! -L "$entry" ] || continue
      compat_name="${entry##*/}"
      [ -e "$HOME/.agent-shared/skills/$compat_name" ] || continue
      is_single_host_record "$compat_name" && continue
      is_managed_or_generated_copy "$entry" || continue
      mkdir -p "$HOME/.agents/skills.back.d" || continue
      compat_backup="$HOME/.agents/skills.back.d/$compat_name"
      compat_n=1
      while [ -e "$compat_backup" ] || [ -L "$compat_backup" ]; do
        compat_backup="$HOME/.agents/skills.back.d/$compat_name.$compat_n"
        compat_n=$((compat_n + 1))
      done
      mv "$entry" "$compat_backup" &&
        ln -s "$HOME/.agent-shared/skills/$compat_name" "$entry" ||
        echo "setup.sh: could not convert $entry; skip"
    done
  else
    link_agent_path "$DOTDIR/agent-shared/skills" "$HOME/.agents/skills" -d "$HOME/.agents/skills.back" ||
      echo "setup.sh: could not link $HOME/.agents/skills; skip"
  fi
  link_agent_path "$DOTDIR/agent-shared/bin" "$HOME/.agents/bin" -d "$HOME/.agents/bin.back" ||
    echo "setup.sh: could not link $HOME/.agents/bin; skip"
  link_agent_path "$DOTDIR/agent-shared/hooks" "$HOME/.agents/hooks" -d "$HOME/.agents/hooks.back" ||
    echo "setup.sh: could not link $HOME/.agents/hooks; skip"
}
if [ -d "$HOME/.agents" ] && [ ! -L "$HOME/.agents" ]; then
  legacy_only=1
  while IFS= read -r -d '' entry; do
    case "${entry##*/}" in
      bin | hooks | skills) [ -L "$entry" ] || legacy_only=0 ;;
      *) legacy_only=0 ;;
    esac
  done < <(find "$HOME/.agents" -mindepth 1 -maxdepth 1 -print0)
  if [ "$legacy_only" = 1 ]; then
    rm -f "$HOME/.agents/bin" "$HOME/.agents/hooks" "$HOME/.agents/skills"
    if ! rmdir "$HOME/.agents" 2>/dev/null; then
      link_agents_compat_entries
    else
      link_agent_path "$HOME/.agent-shared" "$HOME/.agents" || exit 1
    fi
  else
    link_agents_compat_entries
  fi
else
  link_agent_path "$HOME/.agent-shared" "$HOME/.agents" || exit 1
fi

bash "$DOTDIR/agent-shared/bin/private-mcp-install.sh" ||
  echo "setup.sh: Claude private-mcp plugin install failed"

# エージェントの commit を検査する個人の git 設定の hook (.gitconfig.* の hook.agent-*) は、Git 2.54 以降でしか動かない。
if ! git -c hook.dotfiles-probe.command=true -c hook.dotfiles-probe.event=commit-msg hook list commit-msg 2>/dev/null |
  grep -Fxq dotfiles-probe; then
  echo "setup.sh: this Git does not run hooks defined in the config; agent commits are not checked (needs Git 2.54+)" >&2
fi

agy_config="$HOME/.gemini/config"
prepare_config_home "$HOME/.gemini" || exit 1
prepare_config_home "$agy_config" AGENTS.md GEMINI.md skills.json || exit 1
prepare_config_home "$agy_config/plugins" kata pstack dotfiles-reviewers || exit 1
for py_bin in python3 python; do
  if command -v "$py_bin" >/dev/null 2>&1 && "$py_bin" -c '' >/dev/null 2>&1; then break; fi
  py_bin=
done
if [ -n "$py_bin" ]; then
  case "$(uname -s)" in
  MINGW* | MSYS*) "$py_bin" -B "$DOTDIR/agent-shared/bin/smudge-claude-settings.py" --setup || exit 1 ;;
  esac
  "$py_bin" -B "$DOTDIR/agent-shared/bin/setup-kata-profile.py" claude "$HOME/.claude" || exit 1
  "$py_bin" -B "$DOTDIR/agent-shared/bin/setup-kata-profile.py" codex "$HOME/.codex" || exit 1
  if [ -n "${CLAUDE_CONFIG_DIR:-}" ] && [ ! "$CLAUDE_CONFIG_DIR" -ef "$HOME/.claude" ]; then
    "$py_bin" -B "$DOTDIR/agent-shared/bin/setup-kata-profile.py" claude "$CLAUDE_CONFIG_DIR" || exit 1
  fi
  if [ -n "${CODEX_HOME:-}" ] && [ ! "$CODEX_HOME" -ef "$HOME/.codex" ]; then
    "$py_bin" -B "$DOTDIR/agent-shared/bin/setup-kata-profile.py" codex "$CODEX_HOME" || exit 1
  fi
  if dotdir_is_git; then
    configure_antigravity_settings_filter || exit 1
  fi
  prepare_config_home "$HOME/.gemini/antigravity-cli" || exit 1
  (cd "$DOTDIR" && "$py_bin" agent-shared/bin/antigravity-settings-filter.py install) || exit 1
  link_agent_path "$DOTDIR/antigravity/settings.json" "$HOME/.gemini/antigravity-cli/settings.json" -f || exit 1
  link_agent_path "$DOTDIR/antigravity/hooks" "$agy_config/hooks" -d || exit 1
  link_agent_path "$DOTDIR/antigravity/hooks.json" "$agy_config/hooks.json" -f || exit 1
else
  echo "setup.sh: Python unavailable; skip Antigravity settings, hooks and Git filter installation" >&2
fi
link_agent_path "$shared_instructions" "$agy_config/AGENTS.md" -f || exit 1
for file in GEMINI.md skills.json; do
  link_agent_path "$DOTDIR/antigravity/$file" "$agy_config/$file" -f || exit 1
done
link_agent_path "$DOTDIR/antigravity/plugins/dotfiles-reviewers" "$agy_config/plugins/dotfiles-reviewers" -d "$agy_config/dotfiles-reviewers.back" || exit 1
for plugin in kata pstack; do
  if [ -e "$agy_config/plugins/$plugin" ] || [ -L "$agy_config/plugins/$plugin" ]; then
    backup_path "$agy_config/plugins/$plugin" "$agy_config/$plugin.back" >/dev/null || exit 1
  fi
done

setup_memory() (
  set -eu
  umask 077
  bin="$DOTDIR/agent-shared/bin"
  state="$HOME/.local/state/agent-memory"
  unset AGENT_HISTORY_DB
  if [ -L "$state" ]; then
    echo "setup.sh: 個人記憶の保存先にシンボリックリンクは使えません。" >&2
    exit 1
  fi
  python3 "$bin/memory-sqlite" doctor
  if [[ ! -e "$state/personal.active" && ! -L "$state/personal.active" && ! -e "$state/personal.sqlite3" && ! -L "$state/personal.sqlite3" ]]; then
    memory_dir=$(bash "$bin/resolve-memory-dir.sh")
    python3 "$bin/memory-sqlite" setup "$memory_dir"
  else
    python3 "$bin/memory-sqlite" setup
  fi
  python3 "$bin/memory-collector" enable
  bash "$bin/install-memory-collector.sh" "$os_name"
  python3 "$bin/memory-collector" once
  schedule_status=0
  for memory_job in sync consolidate; do
    if [ -f "$HOME/.config/agent-memory/$memory_job.json" ]; then
      bash "$bin/install-memory-sync.sh" "$os_name" "$memory_job" || schedule_status=$?
    fi
  done
  exit "$schedule_status"
)

if [ "${REMOTE_CONTAINERS:-}" = true ] || [ -d /.jbdevcontainer ]; then
  echo "setup.sh: 開発コンテナーでは個人記憶の移行と自動保存を省きます。"
else
  setup_memory
  memory_status=$?
  if [ "$memory_status" -ne 0 ]; then
    echo "setup.sh: 個人記憶の移行、収集、定期実行のいずれかの設定が完了していません。" >&2
    exit "$memory_status"
  fi
fi

echo "please reload shell"
