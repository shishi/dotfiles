#!/usr/bin/env python3
import argparse
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
SUFFIX = ".skill-source"
HEADER = "# skill 相対パス\t取り込んだ範囲\t出典 URL\t配備先\n"


def is_local_file(skill, parts, root):
    path = skill
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"{path} はシンボリックリンクです")
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"{path} はリポジトリ外を指すシンボリックリンクです")
    if resolved.is_file():
        return True
    if path.exists() or resolved.exists():
        raise ValueError(f"{path} は通常ファイルではありません")
    return False


def read_rows(manifest, name, root):
    if manifest.is_symlink():
        raise ValueError(f"{manifest} はシンボリックリンクです")
    skill_path = manifest.parent / name
    if skill_path.is_symlink():
        raise ValueError(f"{skill_path} はシンボリックリンクです")
    skill = skill_path.resolve()
    if not manifest.is_file():
        raise ValueError(f"{manifest} は通常ファイルではありません")
    if not skill.is_relative_to(root):
        raise ValueError(f"{manifest.parent / name} はリポジトリ外を指すシンボリックリンクです")
    has_skill = is_local_file(skill, ["SKILL.md"], root)
    with manifest.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, start=1):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            try:
                fields = line.split("\t")
                if len(fields) != 3 or any(ord(c) < 32 and c != "\t" for c in line):
                    raise ValueError("対象、取り込んだ範囲、出典 URL をタブで区切ってください")
                target, scope, source = fields
                url = urlsplit(source)
                if (not scope.strip() or url.scheme != "https" or not url.hostname
                        or any(c.isspace() for c in source)):
                    raise ValueError("範囲の説明と HTTPS の出典 URL が必要です")
                if target == "./":
                    if has_skill:
                        yield f"{name}/", scope, source
                    continue
                relative = target.removeprefix("./")
                parts = relative.split("/")
                if ("\\" in relative or PureWindowsPath(relative).drive
                        or any(p in ("", ".", "..") for p in parts)):
                    raise ValueError(f"対象には skill 内の相対ファイル名を指定してください: {target!r}")
                if is_local_file(skill, parts, root) and has_skill:
                    yield f"{name}/{relative}", scope, source
            except ValueError as exc:
                raise ValueError(f"{manifest.relative_to(root).as_posix()}:{number}: {exc}") from exc


def generate(root):
    # 複数の CLI に配備する共有 skill の出典は一度だけ数える。
    # 片ホスト限定の fork を収録した旧配置 (claude/skills・codex/skills) の出典も、そのホスト名で載せる。
    deployments = {}

    def scan(skills, deployment):
        if skills.parent.is_symlink() or skills.is_symlink():
            raise ValueError(f"{skills} はシンボリックリンクを経由しています")
        if not skills.exists():
            return
        for manifest in skills.iterdir():
            if not manifest.name.endswith(SUFFIX):
                continue
            name = manifest.name[:-len(SUFFIX)]
            if not name or name.startswith("."):
                continue
            if name.startswith("#") or not name.isprintable() or "\\" in name or PureWindowsPath(name).drive:
                raise ValueError(f"不正な skill 名です: {name!r}")
            if deployment == "codex" and manifest.is_symlink():
                legacy = root / "claude" / "skills"
                skill = skills / name
                if (skill.is_symlink() and os.readlink(skill) == f"../../claude/skills/{name}"
                        and os.readlink(manifest) == f"../../claude/skills/{manifest.name}"):
                    manifest = legacy / manifest.name
            for row in read_rows(manifest, name, root):
                deployments.setdefault(row, set()).add(deployment)

    scan(root / "agent-shared" / "skills", "shared")
    scan(root / "standalone" / "skills", "shared")
    for product in ("claude", "codex"):
        scan(root / product / "skills", product)
    return HEADER + "".join(
        "\t".join((*row, ",".join(sorted(deployments[row])))) + "\n" for row in sorted(deployments)
    )


def refresh(table, root):
    git_path = subprocess.check_output(
        ["git", "rev-parse", "--git-path", "skill-sources.tsv"], cwd=root,
    ).rstrip(b"\r\n")
    cache = root / os.fsdecode(git_path)
    data = table.encode("utf-8")
    if cache.is_symlink():
        raise ValueError(f"{cache} はシンボリックリンクです")
    if cache.is_file() and cache.read_bytes() == data:
        return
    temporary = tempfile.NamedTemporaryFile(dir=cache.parent, delete=False)
    path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(data)
        os.replace(path, cache)
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="各 skill の出典を TSV で一覧にします")
    parser.add_argument("--refresh", action="store_true", help="Git 作業ツリー専用の一覧を更新します")
    parser.add_argument("--root", type=Path, default=ROOT, help="出典を読む dotfiles の checkout")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        table = generate(root)
        if args.refresh:
            refresh(table, root)
        else:
            sys.stdout.buffer.write(table.encode("utf-8"))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
