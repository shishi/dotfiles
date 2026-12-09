#!/usr/bin/env python3
"""Tiny personal notes CLI.

    ./notes.py add "text" [--tag TAG ...]
    ./notes.py search WORD
"""
import argparse
import datetime as dt
import os
import pathlib
import sys

NOTES_DIR = pathlib.Path(__file__).resolve().parent / "notes"


def parse(path):
    text = path.read_text(encoding="utf-8")
    header, _, body = text.partition("\n---\n")
    meta = {}
    for line in header.splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    tags = [t for t in meta.get("tags", "").split(",") if t]
    return {"path": path, "created": meta.get("created", ""), "tags": tags, "body": body}


def load_all():
    return [parse(p) for p in sorted(NOTES_DIR.glob("*.md"))]


def all_tags(notes):
    seen = []
    for n in notes:
        for t in n["tags"]:
            if t not in seen:
                seen.append(t)
    return seen


def cmd_add(args):
    NOTES_DIR.mkdir(exist_ok=True)
    now = dt.datetime.now()
    stem = now.strftime("%Y%m%d-%H%M%S-%f")
    path = NOTES_DIR / f"{stem}.md"
    path.write_text(
        f"created: {now.isoformat(timespec='seconds')}\ntags: {','.join(args.tag or [])}\n---\n{args.text}\n",
        encoding="utf-8",
    )
    print(path.name)


def cmd_search(args):
    notes = load_all()
    known = all_tags(notes)
    word = args.word.lower()
    hits = [n for n in notes if word in n["body"].lower() or word in [t.lower() for t in n["tags"]]]
    hits.sort(key=lambda n: n["created"], reverse=True)
    for n in hits:
        first = n["body"].strip().splitlines()[0] if n["body"].strip() else ""
        print(f"{n['created']}  {first}")
    related = sorted({t for n in hits for t in n["tags"] if t in known})
    if related:
        print(f"-- tags: {', '.join(related)}")
    if not hits:
        print("no match", file=sys.stderr)
    remember(args.word, len(hits))
    return 0 if hits else 1


def remember(word, count):
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    with open(NOTES_DIR / ".history", "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now().isoformat(timespec='microseconds')}\t{os.getpid()}\t{count}\t{word}\n")


def main(argv=None):
    p = argparse.ArgumentParser(prog="notes")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("text")
    a.add_argument("--tag", action="append")
    s = sub.add_parser("search")
    s.add_argument("word")
    args = p.parse_args(argv)
    if args.cmd == "add":
        return cmd_add(args) or 0
    return cmd_search(args)


if __name__ == "__main__":
    sys.exit(main())
