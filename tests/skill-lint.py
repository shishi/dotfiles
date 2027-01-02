"""Git で追跡している skill の形を検査する。使い方: python3 tests/skill-lint.py [repo のルート]

- SKILL.md の frontmatter に name と description があり、name がディレクトリ名と一致する
- name は 64 文字以内の小文字・数字・ハイフンで、claude と anthropic を含まない
- description は 1024 文字以内 (Claude Code と Codex が一覧に載せる上限)
- references/ の各ファイルが SKILL.md から直接リンクされている (参照は 1 段まで)
- skill 内の Markdown の相対リンクが、実在するファイルと見出しを指し、区切りにバックスラッシュを使わない
- claude/agents/*.md の frontmatter に name (ファイル名と一致)・description があり、model は既知の値
引数でルートを渡すと、pre-commit が index から取り出した写しを検査できる。
"""
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def fence_lines(text):
    """(行番号, 行, コードの中か) を返す。閉じるフェンスは開いたものと同じ文字で同じ長さ以上。"""
    opened = None
    for number, line in enumerate(text.splitlines(), 1):
        m = FENCE.match(line)
        if opened is None and m:
            opened = m.group(1)
            yield number, line, True
        elif opened is not None:
            if m and m.group(1)[0] == opened[0] and len(m.group(1)) >= len(opened) and not line.strip(" `~"):
                opened = None
            yield number, line, True
        else:
            yield number, line, False


def tracked(*paths):
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", *paths],
                         capture_output=True, check=False).stdout.decode("utf-8")
    files = [ROOT / p for p in out.split("\0") if p]
    if not files:  # index の写しには .git が無いので、ファイルを直接探す
        for base in paths:
            files += [p for p in (ROOT / base).rglob("*") if p.is_file()]
    return files


def slug(heading):
    # GitHub の見出しアンカー: 小文字にし、英数字・かな漢字・空白・ハイフン以外を除き、空白をハイフンにする
    text = re.sub(r"`([^`]*)`", r"\1", heading.strip()).lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path):
    found, seen = set(), {}
    for _, line, inside in fence_lines(path.read_text(encoding="utf-8")):
        m = None if inside else re.match(r"^ {0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$", line)
        if m:
            base = slug(m.group(1))
            n = seen.get(base, 0)
            seen[base] = n + 1
            found.add(base if n == 0 else f"{base}-{n}")
    return found


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None
    fields, key = {}, None
    for line in text[4:end].splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            key, value = m.group(1), m.group(2).strip()
            if value[:1] in ("'", '"'):
                quote = value[0]
                end = value.find(quote, 1)
                if end < 0:
                    raise ValueError(f"{key}: the quoted value is not closed")
                value = value[1:end]
            else:
                value = re.sub(r"(^|\s)#.*$", "", value).strip()  # 引用符の外の # 以降は YAML のコメント
                if re.search(r":([ \t]|$)", value):
                    # 引用符の無い値の「: 」は YAML では対応付けになり、値を読めない
                    raise ValueError(f"{key}: quote the value; a plain YAML value cannot contain ': '")
            fields[key] = "" if value in ("|", ">", "|-", ">-") else value
        elif key and line.startswith((" ", "\t")):
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


errors = []
files = tracked("agent-shared/skills", "standalone/skills", "claude/skills", "codex/skills")
for path in files:
    rel = path.relative_to(ROOT).as_posix()
    if path.name == "SKILL.md":
        try:
            fields = frontmatter(path)
        except ValueError as error:
            errors.append(f"{rel}: frontmatter {error}")
            continue
        if fields is None:
            errors.append(f"{rel}: frontmatter is missing")
        else:
            name = fields.get("name") or ""
            if name != path.parent.name:
                errors.append(f"{rel}: name {name!r} differs from the directory {path.parent.name!r}")
            if len(name) > 64 or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
                errors.append(f"{rel}: name {name!r} must be up to 64 lowercase letters, digits, and hyphens")
            if re.search(r"claude|anthropic", name):
                errors.append(f"{rel}: name {name!r} must not contain claude or anthropic")
            linked = set()
            for _, line, inside in fence_lines(path.read_text(encoding="utf-8")):
                if not inside:
                    for target in LINK.findall(re.sub(r"`[^`]*`", "", line)):
                        linked.add((path.parent / unquote(target.partition("#")[0])).resolve())
            for reference in sorted((path.parent / "references").rglob("*")):
                if reference.is_file() and reference.resolve() not in linked:
                    errors.append(f"{rel}: {reference.relative_to(path.parent).as_posix()} is not linked from SKILL.md")
            description = fields.get("description", "")
            if not description or description == "|" or description == ">":
                errors.append(f"{rel}: description is missing")
            elif len(description) > 1024:
                errors.append(f"{rel}: description is {len(description)} characters (limit 1024)")
    if path.suffix != ".md":
        continue
    for number, line, inside in fence_lines(path.read_text(encoding="utf-8")):
        if inside:
            continue
        for target in LINK.findall(re.sub(r"`[^`]*`", "", line)):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target):  # https: mailto: など
                continue
            if "\\" in target:
                errors.append(f"{rel}:{number}: link {target} uses backslashes; use / in paths")
                continue
            file_part, _, anchor = target.partition("#")
            file_part, anchor = unquote(file_part), unquote(anchor)
            if file_part.startswith("/"):
                # 配備先 (~/.claude/skills など) から読むエージェントは、repo のルートからのパスを辿れない
                errors.append(f"{rel}:{number}: link {target} starts with /; use a path relative to this file")
                continue
            dest = (path.parent / file_part).resolve() if file_part else path
            if not dest.exists():
                errors.append(f"{rel}:{number}: link target {target} does not exist")
            elif anchor and dest.suffix == ".md" and anchor.lower() not in anchors(dest):
                errors.append(f"{rel}:{number}: heading #{anchor} is not in {file_part or path.name}")

MODELS = re.compile(r"(opus|sonnet|haiku|fable|inherit|claude-[a-z0-9.-]+)")
agents = tracked("claude/agents")
for path in agents:
    if path.suffix != ".md":
        continue
    rel = path.relative_to(ROOT).as_posix()
    try:
        fields = frontmatter(path)
    except ValueError as error:
        errors.append(f"{rel}: frontmatter {error}")
        continue
    if fields is None:
        errors.append(f"{rel}: frontmatter is missing")
        continue
    if fields.get("name") != path.stem:
        errors.append(f"{rel}: name {fields.get('name')!r} differs from the file name")
    if not fields.get("description", "").strip():
        errors.append(f"{rel}: description is missing")
    if "model" in fields and not MODELS.fullmatch(fields["model"]):
        errors.append(f"{rel}: model {fields['model']!r} is not an alias (opus, sonnet, haiku, fable, inherit) or a claude-* model ID")
files = files + agents

sys.stdout.reconfigure(encoding="utf-8")
for error in errors:
    print("NG:", error)
print(f"checked {len(files)} files, {len(errors)} problems")
sys.exit(1 if errors else 0)
