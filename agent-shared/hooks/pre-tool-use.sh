#!/usr/bin/env bash
set -u
HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1

case ${1:-} in
  codex)
    # 同じ Bash 呼び出しで監視を開始し、コマンドごとにシェルをもう一つ起動するのを避けます。
    . "$HOOK_DIR/task-monitor.sh" codex pre-bash
    exit $?
    ;;
  claude)
    # サンドボックス内の gh がキーチェーンを読めず、認証切れに見えるのは macOS です。
    [[ $OSTYPE == darwin* ]] || exit 0
    ;;
  *) exit 1 ;;
esac

input=$(cat)

notify() {
  jq -n --arg m "$1" '{hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:$m}}'
  exit 0
}

# python の bin 名は環境で変わる(python3 / python)。能力で解決する
py_bin=$(command -v python3 || command -v python) || py_bin=""
calls=$(printf '%s' "$input" | "$py_bin" "$HOOK_DIR/../../claude/hooks/lib/detect-wrapped-gh.py" 2>/dev/null)
detector_status=$?

# 検出器が動かないまま黙ると、警告が出ないことを「安全な形」と誤読する。拾い直す後段は
# 無いので、壊れたことを表に出す。
# ただし gh に触れない呼び出しにまで出すと、壊れている間ずっと全 Bash 呼び出しに警告が付く。
# 真の対象は必ず gh を含むので、payload に gh がある場合だけ報告する (python3 不在でも
# 判定できるよう grep で見る)。
if [ "$detector_status" -ne 0 ] \
  && printf '%s' "$input" | grep -qE '(^|[^A-Za-z0-9_-])gh([^A-Za-z0-9_-]|$)'; then
  notify "[gh-sandbox] gh の呼び出し形の検出器 (hooks/lib/detect-wrapped-gh.py) が動作しなかった。この Bash 呼び出しについて、包まれた gh の警告は出ていない (安全と判定されたわけではない)。gh を使う変更なら、gh を直接コマンド位置に書いているか自分で確認すること。検出器の復旧も要る。"
fi

[ -z "$calls" ] && exit 0

read -r -d '' msg <<EOF
[gh-sandbox] この形の gh は sandbox 除外 (excludedCommands の "gh:*") に一致せず、sandbox 内で走る。macOS では keychain が遮断され、トークンが有効でも「The token in ... is invalid」「To re-authenticate, run: gh auth login」を返す。文言は失効時と同一で、出力からは区別できない。

該当した呼び出し (解析後のトークン列であり、元の表記そのままではない):
${calls}

- keychain のトークンを使う呼び出しなら、gh を直接コマンド位置に書く形へ書き換える (env / シェルの -c / xargs / コマンド置換で包まない)。実測で sandbox 外に出るのは \`gh ...\`、\`FOO=1 gh ...\`、パイプや \`&&\` の後ろ、\`nohup gh ...\`、\`command gh ...\`、\`nice gh ...\`。実装上は timeout / time / stdbuf / builtin も照合前に剥がされる対象だが未実測なので、その形を使うなら 1 回確かめること
- GH_TOKEN などトークンを環境変数で渡しているなら keychain は要らないので、この形のままでよい
EOF

notify "$msg"
