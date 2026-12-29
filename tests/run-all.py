#!/usr/bin/env python3
# test-support: ほかのテストを見つけて実行する
"""リポジトリのテストをすべて見つけ、この OS で実行する。

使い方: python3 tests/run-all.py [--list] [--jobs N] [テストのパス...]

登録は要らない。tests/ 直下の実行ファイルと、名前が *.test.* のファイルを対象にする。
何も書かなければ Windows・macOS・Linux のすべてで実行する。例外は、先頭 20 行以内のコメントに書く。

  test-os: windows macos    OS を前提とする処理のテスト。書いた OS だけで実行する
  test-manual: 理由         実行に本人の環境や課金が要るテスト。自動では実行しない
  test-support: 理由        テストから呼ばれる補助ファイル
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/hooks/lib"))
from git_bash import bash

ROOT = Path(__file__).resolve().parents[1]
SYSTEMS = {"win32": "windows", "darwin": "macos", "linux": "linux"}
RUNNERS = {".sh": ["bash"], ".py": [sys.executable, "-X", "utf8", "-B"], ".mjs": ["node"],
           ".lua": ["nvim", "--headless", "-u", "NONE", "-l"]}
# この repo では直さないか、普段の実行に向かないテスト。増やすときは AGENTS.md の説明も直す。
OUTSIDE = {"agent-shared/pstack/": "上流の写し",
           "agent-shared/kata/dist/": "上流の写しから作る生成物",
           "tests/agent-evals/": "モデルの利用枠を使う評価と、その題材"}
MARK = re.compile(r"^\s*(?:#|//|--)\s*test-([a-z]+):\s*(.*?)\s*$")
# 無いとテストが一部の検査を飛ばすツール。zsh と fish は Windows では動かない。
TOOLS = ["git", "gitleaks", "jq", "node", "npm", "nvim", "rg"] + (
    ["fish", "zsh"] if os.name == "posix" else [])
SKIPPED = re.compile(r"^(?:skip|manual)\b|\bskipped=\d", re.IGNORECASE)
# Windows で並行して動かすと、長いものは 1 件 10 分を超える。
TIMEOUT = 1800


class Invalid(ValueError):
    pass


def discover(root=ROOT):
    names = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, check=True,
                           encoding="utf-8").stdout.split("\0")
    return [name for name in names if name and not name.startswith(tuple(OUTSIDE))
            and Path(name).suffix in {*RUNNERS, ".ts", ".js", ".ps1", ".rb"}
            and (name.count("/") == 1 and name.startswith("tests/") or ".test." in Path(name).name)]


def mark(root, name):
    with (root / name).open(encoding="utf-8") as stream:
        found = [m.groups() for _, line in zip(range(20), stream) if (m := MARK.match(line))]
    if len(found) > 1:
        raise Invalid(f"{name}: test- の指定は 1 つだけ書いてください。")
    if not found:
        return "os", set(SYSTEMS.values())
    kind, value = found[0]
    if kind not in ("os", "manual", "support"):
        raise Invalid(f"{name}: test-{kind} という指定はありません。")
    if not value:
        raise Invalid(f"{name}: test-{kind} の値がありません。")
    if kind != "os":
        return kind, value
    systems = set(value.split())
    if not systems < set(SYSTEMS.values()):
        raise Invalid(f"{name}: test-os には windows・macos・linux のうち 1 つか 2 つを書いてください。")
    return kind, systems


def plan(root, system):
    run, skip = [], []
    for name in discover(root):
        kind, value = mark(root, name)
        if kind == "os" and Path(name).suffix not in RUNNERS:
            raise Invalid(f"{name}: この拡張子の実行方法が tests/run-all.py にありません。")
        if kind == "os" and system in value:
            run.append(name)
        elif kind != "support":
            skip.append((name, f"対象 OS は {' '.join(sorted(value))}" if kind == "os" else f"手動: {value}"))
    return run, skip


def execute(root, name):
    command = [*RUNNERS[Path(name).suffix], name]
    if os.name == "nt":
        # PowerShell から起動しても、Git Bash の基本コマンドを PATH の先頭で見つけられるようにする。
        command = [str(bash()), "-c", 'exec "$@"', "_", *command]
    started = time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home, tempfile.TemporaryFile() as log:
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        if os.name == "nt":
            # 無いと Windows PowerShell が作業フォルダー (リポジトリの直下) へキャッシュを書く。
            Path(home, "AppData/Local").mkdir(parents=True)
        try:
            code = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=TIMEOUT).returncode
        except subprocess.TimeoutExpired:
            code = f"{TIMEOUT} 秒で打ち切り"
        except OSError as error:
            code = str(error)
        log.seek(0)
        return code, time.monotonic() - started, log.read().decode("utf-8", "replace")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("tests", nargs="*")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        run, skip = plan(ROOT, SYSTEMS[sys.platform])
    except Invalid as error:
        sys.exit(str(error))
    if args.tests:
        unknown = set(args.tests) - set(run)
        if unknown:
            sys.exit(f"この OS で実行するテストにありません: {' '.join(sorted(unknown))}")
        run = args.tests
    for name, reason in [*OUTSIDE.items(), *skip]:
        print(f"対象外 {name} ({reason})")
    if args.list:
        print(*run, sep="\n")
        return 0
    missing = [tool for tool in TOOLS if not shutil.which(tool)]
    if missing:
        print(f"次のツールが無いので、使う検査は失敗するか省略されます: {' '.join(missing)}", flush=True)
    failed = []
    with ThreadPoolExecutor(args.jobs) as pool:
        jobs = {pool.submit(execute, ROOT, name): name for name in run}
        for job in as_completed(jobs):
            code, seconds, output = job.result()
            print(f"{'失敗' if code != 0 else '成功'} {jobs[job]} ({seconds:.0f} 秒)", flush=True)
            for line in output.splitlines():
                if SKIPPED.search(line):
                    print(f"    省略: {line.strip()}", flush=True)
            if code != 0:
                failed.append(jobs[job])
                print(f"--- 終了: {code}\n{output[-6000:]}\n---", flush=True)
    print(f"{len(run)} 件中 {len(failed)} 件失敗", *sorted(failed), sep="\n  ")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
