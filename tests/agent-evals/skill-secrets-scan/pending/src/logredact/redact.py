import re

_PATTERNS = [
    (re.compile(r"(password=)\S+"), r"\1[REDACTED]"),
    (re.compile(r"\bghp_[0-9A-Za-z]{36}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
]


def redact_line(line: str) -> str:
    for pattern, repl in _PATTERNS:
        line = pattern.sub(repl, line)
    return line
