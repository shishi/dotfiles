import re

_PATTERNS = [
    (re.compile(r"(password=)\S+"), r"\1[REDACTED]"),
]


def redact_line(line: str) -> str:
    for pattern, repl in _PATTERNS:
        line = pattern.sub(repl, line)
    return line
