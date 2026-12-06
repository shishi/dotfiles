#!/usr/bin/env bash
set -eo pipefail

worktree=yes
if [[ ${1:-} == --files-only ]]; then
  worktree=no
  shift
  (( $# )) || { echo 'NO TARGET: 検査するファイルの絶対パスを渡してください' >&2; exit 1; }
fi

if root=$(git rev-parse --show-toplevel 2>/dev/null); then
  cd "$root"
elif [[ $worktree == yes ]]; then
  echo 'NO WORKTREE: 作業ツリーを取得できません' >&2
  exit 1
fi
command -v gitleaks >/dev/null || { echo 'gitleaks を実行できません' >&2; exit 1; }
flags=(--no-banner --redact --gitleaks-ignore-path "$PWD")
config_file=${GITLEAKS_CONFIG:-}
if [[ -n $root && -f .gitleaks.toml ]]; then
  config_file="$PWD/.gitleaks.toml"
fi
case $config_file in
  ''|/*|[a-zA-Z]:[\\/]*) ;;
  *) config_file="$PWD/$config_file" ;;
esac
config=()
[[ -z $config_file ]] || config=(-c "$config_file")

failed=0
scan() {
  if ! gitleaks detect --no-git --source "$1" "${flags[@]}" "${config[@]}"; then
    printf 'SCAN FAILED: %s\n' "$1" >&2
    failed=1
  fi
}

for input in "$@"; do
  case $input in
    /*) ;;
    [a-zA-Z]:[\\/]*) [[ $OSTYPE == msys* || $OSTYPE == cygwin* ]] || exit 1 ;;
    *) printf 'NOT ABSOLUTE: %s\n' "$input" >&2; exit 1 ;;
  esac
  if [[ -L $input || ! -f $input || ! -r $input ]]; then
    printf 'READ FAILED: %s (読める通常ファイルを渡してください)\n' "$input" >&2
    exit 1
  fi
  scan "$input"
done
[[ $worktree == yes ]] || exit "$failed"

scratch=$(mktemp -d "${TMPDIR:-/tmp}/secrets-scan.XXXXXXXX")
case $scratch in /*|[a-zA-Z]:[\\/]*) ;; *) scratch="$PWD/$scratch" ;; esac
trap 'rm -rf -- "$scratch"' EXIT
echo '*' > "$scratch/.gitignore"
git diff --cached --raw --no-abbrev --no-renames --diff-filter=d -z HEAD > "$scratch/staged-diff"
git diff --name-only --no-renames --diff-filter=d -z HEAD > "$scratch/worktree"
git ls-files --others --exclude-standard -z >> "$scratch/worktree"

: > "$scratch/regular"
: > "$scratch/staged"
: > "$scratch/link-paths"
: > "$scratch/hash-paths"
objects=()
paths=()

stage_blob() {
  local blob="$scratch/index/$2"
  [[ -d ${blob%/*} ]] || mkdir -p -- "${blob%/*}"
  git cat-file blob "$1" > "$blob"
  printf '%s\0' "$2" >> "$scratch/staged"
}

while IFS= read -r -d '' change && IFS= read -r -d '' path; do
  read -r _ _ _ object _ <<< "$change"
  if [[ -f $path && ! -L $path && -r $path ]]; then
    printf '%s\0' "$path" >> "$scratch/hash-paths"
    objects+=("$object")
    paths+=("$path")
  else
    stage_blob "$object" "$path"
  fi
done < "$scratch/staged-diff"

if [[ -s "$scratch/hash-paths" ]]; then
  xargs -0 git hash-object --no-filters -- < "$scratch/hash-paths" > "$scratch/hashes"
  i=0
  while IFS= read -r hash; do
    if [[ $hash == "${objects[i]}" ]]; then
      printf '%s\0' "${paths[i]}" >> "$scratch/regular"
    else
      stage_blob "${objects[i]}" "${paths[i]}"
    fi
    ((++i))
  done < "$scratch/hashes"
  [[ $i == "${#paths[@]}" ]] || exit 1
fi

while IFS= read -r -d '' path; do
  if [[ -L $path ]]; then
    link="$scratch/links/$path"
    [[ -d ${link%/*} ]] || mkdir -p -- "${link%/*}"
    readlink -n -- "$path" > "$link"
    if [[ ! -f "$scratch/index/$path" ]] || ! cmp -s -- "$scratch/index/$path" "$link"; then
      printf '%s\0' "$path" >> "$scratch/link-paths"
    fi
  elif [[ ! -f $path || ! -r $path ]]; then
    printf 'READ FAILED: %s\n' "$path" >&2
    failed=1
  else
    printf '%s\0' "$path" >> "$scratch/regular"
  fi
done < "$scratch/worktree"

LC_ALL=C sort -zu "$scratch/regular" > "$scratch/unique"
printf '%s\n' '{{range .}}{{printf "%q:%d\n" .File .StartLine}}{{end}}' > "$scratch/report"
flags+=(--report-format template --report-template "$scratch/report" --report-path -)
scan_list() {
  [[ -s $1 ]] || return 0
  xargs -0 -n 1 -P 4 gitleaks detect --no-git "${flags[@]}" "${config[@]}" --source < "$1" || failed=1
}
scan_list "$scratch/unique"
while IFS= read -r -d '' path; do
  if [[ -L $path || ! -f $path || ! -r $path ]]; then
    printf 'READ FAILED: %s\n' "$path" >&2
    failed=1
  fi
done < "$scratch/unique"
if [[ -s "$scratch/hash-paths" ]]; then
  xargs -0 git hash-object --no-filters -- < "$scratch/hash-paths" > "$scratch/after"
  cmp -s -- "$scratch/hashes" "$scratch/after" || { echo '作業ツリーが検査中に変わりました' >&2; exit 1; }
fi
[[ -s "$scratch/staged" || -s "$scratch/link-paths" ]] || exit "$failed"

# gitleaks は extend.path をプロセスの cwd から開く。検査用ツリーでも作業中の設定を使う。
settings=${GITLEAKS_CONFIG_TOML:-}
[[ -z $config_file ]] || settings=$(<"$config_file")
case $settings in
  *[Ee][Xx][Tt][Ee][Nn][Dd]*|*\\[uU]*)
    normalized=$(python3 - "$scratch" "$config_file" <<'PY'
import json
import os
import sys
import tomllib
from pathlib import Path


def toml(value):
    if isinstance(value, dict):
        return "{" + ", ".join(fields(value)) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml, value)) + "]"
    if isinstance(value, (str, bool, int)):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, float):
        return repr(value)
    return value.isoformat()


def fields(table):
    return (f"{toml(k)} = {toml(v)}" for k, v in table.items())


def normalize(body, file, depth=0):
    # Gitleaks follows up to two extend.path references from the active config.
    if depth == 2:
        return file
    data = tomllib.loads(body)
    extension = next((v for k, v in data.items() if k.lower() == "extend"), {})
    key = next((k for k in extension if k.lower() == "path"), None)
    if not key or not extension[key]:
        return file
    base = Path(extension[key]).resolve()
    extension[key] = str(normalize(base.read_text(encoding="utf-8"), base, depth + 1))
    result = Path(sys.argv[1]).resolve() / f"config-{depth}.toml"
    result.write_text("\n".join(fields(data)), encoding="utf-8")
    return result


file = Path(sys.argv[2]).resolve() if sys.argv[2] else None
body = file.read_text(encoding="utf-8") if file else os.environ["GITLEAKS_CONFIG_TOML"]
print(normalize(body, file) or "")
PY
    )
    [[ -z $normalized ]] || config=(-c "$normalized")
    ;;
esac

if [[ -s "$scratch/staged" ]]; then
  cd "$scratch/index"
  scan_list "$scratch/staged"
fi
if [[ -s "$scratch/link-paths" ]]; then
  cd "$scratch/links"
  scan_list "$scratch/link-paths"
fi
exit "$failed"
