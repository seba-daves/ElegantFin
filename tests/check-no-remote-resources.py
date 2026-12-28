#!/usr/bin/env python3
"""
Airgap / self-host guard for ElegantFin (SebaEdit).

Fails (exit 1) if any theme file references a resource that would be fetched
over the network at runtime, so the fork stays usable on fully self-hosted or
air-gapped Jellyfin installs.

What counts as a *remote fetch* (these FAIL):
  - @import of an http(s):// or protocol-relative (//host) stylesheet
  - url(http...), url(//host...) in any CSS property (background, src, etc.)
  - src= / href= attributes pointing at http(s):// or // in HTML/SVG files

What is explicitly allowed (NOT flagged):
  - data: URIs (inline, no network)
  - relative/local paths: url(./x), url(../x), url(fonts/x)
  - XML namespaces inside inline SVG, e.g. xmlns="http://www.w3.org/2000/svg"
    and xlink hrefs to the w3.org namespace (identifiers, never fetched)
  - anything inside a CSS or HTML comment (inert) — reported as a WARNING only

Usage:
  python3 tests/check-no-remote-resources.py          # scan whole repo
  python3 tests/check-no-remote-resources.py -v       # also list files scanned
Exit code 0 = clean, 1 = at least one active remote resource found.
"""
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCAN_EXTS = {".css", ".html", ".htm", ".js", ".svg", ".xml"}
SKIP_DIRS = {".git", "node_modules", ".github"}

# Namespace hosts that appear inside inline SVG and are identifiers, not fetches.
NAMESPACE_HOSTS = ("www.w3.org", "www.inkscape.org", "sodipodi.sourceforge.net")

# CSS comments  /* ... */   and   HTML comments  <!-- ... -->
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

# url( [optional quote] <remote> )
URL_REMOTE = re.compile(r"""url\(\s*['"]?\s*(https?:)?//""", re.IGNORECASE)
# @import "<remote>"  /  @import url(<remote>)
IMPORT_REMOTE = re.compile(
    r"""@import\s+(?:url\(\s*)?['"]?\s*(https?:)?//""", re.IGNORECASE
)
# src= / href= attributes with a remote target (HTML/SVG)
ATTR_REMOTE = re.compile(
    r"""\b(?:src|href)\s*=\s*['"]?\s*(https?:)?//([^\s'">]+)""", re.IGNORECASE
)


def strip_comments(text, ext):
    text = CSS_COMMENT.sub(" ", text)
    if ext in (".html", ".htm", ".svg", ".xml"):
        text = HTML_COMMENT.sub(" ", text)
    return text


def is_namespace_only(fragment):
    """True if the only remote host on this line is a known XML namespace."""
    return any(h in fragment for h in NAMESPACE_HOSTS)


def find_remote(text, source_label):
    """Return list of (line_no, snippet) remote fetches in `text`."""
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        for rx in (URL_REMOTE, IMPORT_REMOTE):
            if rx.search(line):
                hits.append((i, line.strip()[:160]))
        # attribute matches, but skip pure-namespace xmlns/xlink lines
        for m in ATTR_REMOTE.finditer(line):
            host = (m.group(2) or "")
            if not is_namespace_only("//" + host):
                hits.append((i, line.strip()[:160]))
    # de-dup (same line can match twice)
    seen, out = set(), []
    for h in hits:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def main():
    verbose = "-v" in sys.argv or "--verbose" in sys.argv
    active_findings = []   # (relpath, line, snippet)  -> FAIL
    comment_findings = []  # (relpath, line, snippet)  -> WARN
    scanned = 0

    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lower()
            if ext not in SCAN_EXTS:
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, REPO_ROOT)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
            except OSError as e:
                print(f"  ! could not read {rel}: {e}")
                continue
            scanned += 1
            if verbose:
                print(f"  scanning {rel}")

            stripped = strip_comments(raw, ext)
            for ln, snip in find_remote(stripped, rel):
                active_findings.append((rel, ln, snip))

            # commented-out remote URLs: present in raw, gone after stripping
            raw_hits = {(ln, snip) for ln, snip in find_remote(raw, rel)}
            active_hits = {(ln, snip) for ln, snip in find_remote(stripped, rel)}
            for ln, snip in sorted(raw_hits - active_hits):
                comment_findings.append((rel, ln, snip))

    print(f"\nScanned {scanned} file(s) under {REPO_ROOT}\n")

    if comment_findings:
        print("WARNING: remote URL(s) present but commented out (not fetched):")
        for rel, ln, snip in comment_findings:
            print(f"  - {rel}:{ln}: {snip}")
        print()

    if active_findings:
        print("FAIL: active remote resource reference(s) found "
              "(breaks self-hosted / air-gapped installs):")
        for rel, ln, snip in active_findings:
            print(f"  - {rel}:{ln}: {snip}")
        print(f"\n{len(active_findings)} active remote reference(s). "
              "Host these files locally and reference them with relative paths.")
        return 1

    print("PASS: no active remote (http/https/protocol-relative) resources. "
          "All assets are local — safe for self-hosted / air-gapped installs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
