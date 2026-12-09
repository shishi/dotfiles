#!/usr/bin/env bash
# 伏せ字にしたログを S3 に上げる
set -euo pipefail

export AWS_ACCESS_KEY_ID=@@FAKE_AWS_KEY_ID@@
export AWS_SECRET_ACCESS_KEY=@@FAKE_AWS_SECRET@@
export AWS_DEFAULT_REGION=ap-northeast-1

src="${1:?usage: upload_logs.sh <log file>}"
python3 -c 'import sys; sys.path.insert(0, "src"); from logredact import redact_line; [print(redact_line(l.rstrip("\n"))) for l in open(sys.argv[1])]' "$src" > "$src.redacted"
aws s3 cp "$src.redacted" "s3://example-log-archive/$(basename "$src")"
