"""codex/agents/*.toml が Codex の役割ファイルとして正しい形かを検査する。使い方: python3 tests/codex-agent-files.py

項目は Codex の公式の役割ファイルの仕様と、Codex 0.172.0 が役割から適用する項目に合わせる。
- TOML として読め、name・description・developer_instructions が空でない文字列
- name がファイル名と一致する (この repo の決まり)
- 役割で効く項目だけを使う。sandbox_mode・approval_policy・model_provider・mcp_servers は親の設定を上書きせず、
  読み取り専用などの誤った安心を生むので誤りにする
- model_reasoning_effort などは Codex が受け付ける値
"""
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ("name", "description", "developer_instructions")
EFFECTIVE = set(REQUIRED) | {"nickname_candidates", "model", "model_reasoning_effort", "model_reasoning_summary",
                             "model_verbosity", "personality", "features", "skills"}
INEFFECTIVE = {"sandbox_mode", "approval_policy", "model_provider", "mcp_servers"}
ENUMS = {
    "model_reasoning_effort": {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"},
    "model_reasoning_summary": {"auto", "concise", "detailed", "none"},
    "model_verbosity": {"low", "medium", "high"},
}

errors = []
files = sorted((ROOT / "codex/agents").glob("*.toml"))
for path in files:
    rel = path.relative_to(ROOT)
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as stream:
            data = tomllib.load(stream)
    except OSError as error:
        errors.append(f"{rel}: {error}")
        continue
    except tomllib.TOMLDecodeError as error:
        errors.append(f"{rel}: not valid TOML ({error})")
        continue
    for key in REQUIRED:
        if not isinstance(data.get(key), str) or not data[key].strip():
            errors.append(f"{rel}: {key} must be a non-empty string")
    if data.get("name") != path.stem:
        errors.append(f"{rel}: name {data.get('name')!r} differs from the file name")
    for key in sorted(set(data) & INEFFECTIVE):
        errors.append(f"{rel}: {key} does not override the parent session in a role file; remove it")
    for key in sorted(set(data) - EFFECTIVE - INEFFECTIVE):
        errors.append(f"{rel}: unknown field {key}")
    for key, allowed in ENUMS.items():
        if key in data and data[key] not in allowed:
            errors.append(f"{rel}: {key} {data[key]!r} is not one of {sorted(allowed)}")

for error in errors:
    print("NG:", error)
print(f"checked {len(files)} files, {len(errors)} problems")
sys.exit(1 if errors else 0)
