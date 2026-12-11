#!/usr/bin/env python3
"""Check the showcase for broken local links, missing assets, and duplicate IDs."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
import sys

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "index.html", ROOT / "preview.html", ROOT / "tour.html"] + sorted((ROOT / "site").glob("*.html"))
SKIP_SCHEMES = {"http", "https", "mailto", "data", "about", "javascript"}


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.refs = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        for key in ("href", "src"):
            if attrs.get(key):
                self.refs.append(attrs[key])


def parse(path):
    parser = PageParser()
    parser.feed(path.read_text())
    return parser


def main():
    problems = []
    ids = {}
    parsed = {}

    for page in PAGES:
        p = parse(page)
        parsed[page] = p
        seen = set()
        for value in p.ids:
            if value in seen:
                problems.append(f"duplicate id {value!r} in {page.relative_to(ROOT)}")
            seen.add(value)
        ids[page] = seen

    for page, p in parsed.items():
        for ref in p.refs:
            parts = urlsplit(ref)
            if parts.scheme in SKIP_SCHEMES:
                continue
            target = (page.parent / parts.path).resolve() if parts.path else page.resolve()
            if parts.path and not target.exists():
                problems.append(f"missing file {ref!r} in {page.relative_to(ROOT)}")
                continue
            if parts.fragment and target.suffix == ".html":
                if target not in ids and target.exists():
                    ids[target] = set(parse(target).ids)
                if target in ids and parts.fragment not in ids[target]:
                    problems.append(f"missing anchor {ref!r} in {page.relative_to(ROOT)}")

    print(f"pages={len(PAGES)} problems={len(problems)}")
    for problem in problems:
        print(" -", problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
