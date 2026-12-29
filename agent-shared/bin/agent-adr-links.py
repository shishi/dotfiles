"""stage した ADR の置き換えで、置き換えを宣言した ADR と相手の ADR が互いにリンクしているかを検査する (adr skill)。
使い方: python3 agent-adr-links.py  (pre-commit から呼ぶ)

ADR の置き場所 (docs/adr・docs/ADR・doc/adr・doc/architecture/decisions・adr・ADR) にある、番号で始まる Markdown を対象にする。
置き換えの宣言は「状態欄」にあり、置き換え・supersede・replace の語を伴うリンク。状態欄は、`状態:`・`Status:` の行、
Supersede(s/d)・Superseded by で始まる行、状態・Status の見出しの節 (コードブロックを除く)。節では語が出た行から後を数える。
stage した ADR があるディレクトリについて、commit 後の内容 (index) で次を確かめる。
- 状態欄で相手を指したら、相手もリンクし返している。adr skill の雛形では置き換え元へのリンクを「関連」に書くので、
  逆リンクは本文 (コードブロックとインラインコードを除く) のどこにあってもよい。
- 消した ADR と改名前のパスを、残った ADR の本文が指していない。
リンクは `[x](path.md)`・`[x](<path.md> "title")`・参照形式 (`[x][r]` と `[r]: path.md`) を読み、URL エンコードを戻す。
`/` で始まるリンクは repo のルートからのパスとして扱う。読まないもの: 表の形の状態欄、状態の行の次の行に続けたリンク、
字下げのコードブロックと HTML コメントの区別 (中のリンクも数える)。
"""
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote

ADR = re.compile(r"(^|/)(docs?/(adr|ADR)|doc/architecture/decisions|adr|ADR)/_?\d[^/]*\.md$")
STATUS_LINE = re.compile(r"^\s*(?:[-*]\s*)?\**(?:(?:状態|ステータス|status)\**\s*[:：]|(?:supersede[sd]?|superseded by)\b)", re.I)
STATUS_HEADING = re.compile(r"^#{1,6}\s*(状態|ステータス|status)\s*$", re.I)
HEADING = re.compile(r"^#{1,6}\s")
FENCE = re.compile(r"^[ \t>]*(`{3,}|~{3,})")
INLINE_LINK = re.compile(r"\]\(\s*(?:<([^>\n]+?\.md)(?:#[^>]*)?>|([^)\s<>]+?\.md)(?:#[^)\s>]*)?)"
                         r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
REFERENCE = re.compile(r"^\s*\[([^\]]+)\]:\s*(?:<([^>\n]+?\.md)(?:#[^>]*)?>|(\S+?\.md)(?:#\S*)?)(?:\s|$)")
REFERENCE_USE = re.compile(r"\[([^\]]+)\](?:\[([^\]]*)\])?(?![(:])")
SUPERSEDE_WORD = re.compile(r"置き換|置換|supersed|replace", re.I)


def git(*args):
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], capture_output=True, check=True).stdout


def index_text(path):
    result = subprocess.run(["git", "show", f":0:{path}"], capture_output=True)
    return result.stdout.decode("utf-8", errors="replace") if result.returncode == 0 else None


def resolve(path, target):
    target = unquote(target)
    if target.startswith(("http:", "https:", "mailto:")):
        return None
    if target.startswith("/"):
        other = posixpath.normpath(target.lstrip("/"))
    else:
        other = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    return other if other != path and ADR.search(other) else None


def code_free_lines(text):
    """コードブロックの外の行を返す (閉じのフェンスは記号だけの行。info string 付きの行は中身)。"""
    fence = None
    for line in text.split("\n"):
        m = FENCE.match(line)
        if fence is None and m:
            fence = m.group(1)
            continue
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip(" \t`~>"):
                fence = None
            continue
        yield line


def read_links(path, text):
    """(状態欄で置き換えを宣言したリンク, 本文のどこかのリンク) を返す。どちらもコードを除く。"""
    lines = list(code_free_lines(text))
    definitions = {}
    for line in lines:
        m = REFERENCE.match(line)
        if m:
            definitions.setdefault(m.group(1).lower(), m.group(2) or m.group(3))
    status, anywhere, in_section, section_word = set(), set(), False, False
    for line in lines:
        plain = re.sub(r"(`+).*?\1", " ", line)
        targets = [a or b for a, b in INLINE_LINK.findall(plain)]
        targets += [m.group(2) or m.group(3) for m in [REFERENCE.match(plain)] if m]
        targets += [definitions[(ref or label).lower()] for label, ref in REFERENCE_USE.findall(plain)
                    if (ref or label).lower() in definitions]
        others = {o for o in (resolve(path, t) for t in targets) if o}
        anywhere |= others
        if HEADING.match(line):
            in_section, section_word = bool(STATUS_HEADING.match(line)), False
            continue
        has_word = bool(SUPERSEDE_WORD.search(plain))
        if in_section:
            section_word = section_word or has_word
            if section_word:
                status |= others
        elif STATUS_LINE.match(line) and has_word:
            status |= others
    return status, anywhere


def main():
    sys.stderr.reconfigure(encoding="utf-8")
    # 改名は消した旧パスと追加した新パスに分けて見る (旧パスへのリンクが残るのを止めるため)
    staged = {p.decode("utf-8", errors="replace")
              for p in git("diff", "--cached", "--name-only", "-z", "--no-renames", "--diff-filter=ACDMR").split(b"\0") if p}
    staged_adrs = {p for p in staged if ADR.search(p)}
    if not staged_adrs:
        return 0
    directories = {posixpath.dirname(p) for p in staged_adrs}
    adrs = [p.decode("utf-8", errors="replace") for p in git("ls-files", "-z", "--", *directories).split(b"\0") if p]
    status, anywhere = {}, {}
    for path in adrs:
        if ADR.search(path) and posixpath.dirname(path) in directories:
            text = index_text(path)
            if text is not None:
                status[path], anywhere[path] = read_links(path, text)

    def links_of(path):
        # 別のディレクトリの ADR も、index にあれば読む
        if path not in anywhere:
            text = index_text(path)
            if text is None:
                return None
            status[path], anywhere[path] = read_links(path, text)
        return anywhere[path]

    problems = set()
    for path, targets in sorted(status.items()):
        for other in sorted(targets):
            if path not in staged_adrs and other not in staged_adrs:
                continue
            back = links_of(other)
            if back is None:
                problems.add(f"{path}: links to {other}, which is not in the commit")
            elif path not in back:
                problems.add(f"{path}: {other} does not link back; update both ADRs in the same commit")
    missing = {p for p in staged_adrs if index_text(p) is None}
    for path, targets in sorted(anywhere.items()):
        for other in sorted(targets & missing):
            problems.add(f"{path}: links to {other}, which is not in the commit")
    for problem in sorted(problems):
        print(problem, file=sys.stderr)
    if problems:
        print("agent adr links: an ADR that declares a supersession in its status and the other ADR must link to each other, "
              "and no ADR may keep a link to a removed or renamed ADR (adr skill).", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
