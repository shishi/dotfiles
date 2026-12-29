"""stage した Markdown の追加した行を、writing-prose skill の日本語の表記の決まりで検査する。
使い方: python3 agent-prose-lint.py [--all <file>...]
  引数なし: git の index にある変更のうち、追加・変更した *.md の追加した行だけを検査する (pre-commit から呼ぶ)。
  --all: 指定したファイルの全行を検査する (既存の文の点検に使う)。

検査する決まり (writing-prose の「日本語の表記」の表):
- 和文と半角英数の間に半角スペースを入れる
- 「行う」と書き、「行なう」は使わない
- カタカナ語の末尾の長音を付ける (サーバー、ユーザーなど)
- 数字・英字は半角で書く
- 一文に読点が 3 つ以上付いたら文を分ける
コードブロック・インラインコード・URL・リンク先・HTML タグは検査しない。「」で引用した語と > で始まる引用行は、送り仮名と長音の検査から外す。
"""
import re
import subprocess
import sys

JA = "ぁ-ゖァ-ヺー一-鿿々〆"
RULES = [
    ("和文と半角英数の間に半角スペースを入れる", re.compile(rf"[{JA}][A-Za-z0-9]|[A-Za-z0-9][{JA}]"), False),
    ("「行なう」ではなく「行う」と書く", re.compile(r"行な[わいうえおっ]"), True),
    ("カタカナ語の末尾に長音を付ける", re.compile(r"(ユーザ|サーバ|フォルダ|パラメータ|コンピュータ|ブラウザ|エディタ|プリンタ|マネージャ|コンテナ|スキャナ|ドライバ|フィルタ)(?![ーァ-ヺ])"), True),
    ("数字と英字は半角で書く", re.compile(r"[Ａ-Ｚａ-ｚ０-９]"), False),
]
FENCE = re.compile(r"^[ \t>]*(`{3,}|~{3,})")  # リストの字下げや引用 (>) の中のフェンスも数える
KANA = re.compile(r"[ぁ-ゖァ-ヺ]")  # 仮名を含む文書だけを日本語の文書として検査する (中国語の文書を除く)


def prose(line):
    line = re.sub(r"(`+)(?:(?!\1).)+?\1", " ", line)
    line = re.sub(r"\]\([^)]*\)", "]", line)
    line = re.sub(r"<[^>]+>", " ", line)
    return re.sub(r"https?://\S+", " ", line)


BLOCK_START = re.compile(r"^\s*(#{1,6}\s|[-*+]\s|\d+[.)]\s|\|)")


def prose_lines(text):
    """コード (フェンス・字下げのコードブロック) を除いた (行番号, 本文, 引用行か) を返す。"""
    opened, previous_blank, in_indented = None, True, False
    in_list = False
    # Git と同じく改行 (\n) だけで行を分ける
    for number, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        m = FENCE.match(line)
        if opened is None and m:
            opened = m.group(1)
            continue
        if opened is not None:
            if m and m.group(1)[0] == opened[0] and len(m.group(1)) >= len(opened) and not line.strip(" `~>"):
                opened = None
            continue
        if re.match(r"^\s*([-*+]|\d+[.)])\s", line):
            in_list = True
        elif line.strip() and not line[:1].isspace():
            in_list = False
        # リストの中の字下げは続きの文として扱い、それ以外の空行の後の 4 字下げをコードとする
        indented = bool(re.match(r"^( {4,}|\t)\S", line)) and (previous_blank or in_indented) and not in_list
        in_indented = indented
        previous_blank = not line.strip()
        if indented or not line.strip():
            yield number, None, False
            continue
        # 引用かどうかはインラインコードを除く前の行で判定する (リストの中の引用も含む)
        is_quote = bool(re.match(r"^\s*(?:(?:[-*+]|\d+[.)])\s+)*>", line))
        yield number, prose(line), is_quote


def check_text(path, text, wanted=None):
    if not KANA.search(text):
        return []
    problems, paragraph = [], []

    def flush():
        # 改行をまたぐ一文の読点も数える。表の行はセルごとに数える。
        if not paragraph:
            return
        joined, owners = "", []
        for number, body in paragraph:
            joined += body
            owners += [number] * len(body)
        start = 0
        for m in re.finditer(r"[。！？|]|$", joined):
            sentence = joined[start:m.start()]
            lines = set(owners[start:m.start()])
            if sentence.count("、") >= 3 and (wanted is None or lines & wanted):
                problems.append(f"{path}:{min(lines)}: 一文に読点が 3 つ以上あるので文を分ける: {sentence.strip()[:40]}…")
            start = m.end()
        paragraph.clear()

    for number, body, is_quote in prose_lines(text):
        if body is None:
            flush()
            continue
        if BLOCK_START.match(body) or body.lstrip().startswith("|"):
            flush()
        paragraph.append((number, body))
        if body.lstrip().startswith("|"):
            flush()
        if wanted is not None and number not in wanted:
            continue
        # > の引用行は原文を保つので、「」の引用と同じく送り仮名と長音を当てない
        unquoted = "" if is_quote else re.sub(r"「[^」]*」", "「」", body)
        for name, rx, skip_quotes in RULES:
            hit = rx.search(unquoted if skip_quotes else body)
            if hit:
                problems.append(f"{path}:{number}: {name}: …{body[max(0, hit.start() - 8):hit.end() + 8].strip()}…")
    flush()
    return problems


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def unquote(name):
    # 空白・引用符・逆スラッシュを含むパスは C 形式の引用で出る
    if len(name) >= 2 and name[0] == name[-1] == '"':
        return name[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1").decode("utf-8", "replace")
    return name


def staged():
    # 利用者の diff の設定 (色・外部 diff・textconv) に左右されないよう明示し、名前の変更も追う。
    diff = git("-c", "core.quotePath=false", "diff", "--cached", "-U0", "--inter-hunk-context=0", "-M", "--no-color",
               "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
               "--diff-filter=AMR").decode("utf-8", errors="replace")
    added, path, remaining = {}, None, 0
    for line in diff.split("\n"):
        # hunk の中の行は、本文が「++ 」で始まっても見出しと取り違えないよう、行数を数えて読み飛ばす
        if remaining > 0:
            if line[:1] in "+-":
                remaining -= 1
            continue
        if line.startswith("+++ "):
            target = unquote(line[4:].rstrip("\t"))
            path = target[2:] if target.startswith("b/") and target.endswith(".md") else None
            if path is not None:
                added.setdefault(path, set())
            continue
        m = re.match(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if m:
            removed, start, count = int(m.group(1) or 1), int(m.group(2)), int(m.group(3) or 1)
            remaining = removed + count
            if path is not None:
                added[path].update(range(start, start + count))
    problems = []
    for path, lines in added.items():
        if lines:
            text = git("show", f":0:{path}").decode("utf-8", errors="replace")
            problems += check_text(path, text, lines)
    return problems


def main():
    sys.stderr.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--all"]:
        problems = []
        for path in sys.argv[2:]:
            with open(path, encoding="utf-8") as f:
                problems += check_text(path, f.read())
    else:
        problems = staged()
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print("agent prose lint: the lines above break the Japanese style rules in the writing-prose skill.", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
