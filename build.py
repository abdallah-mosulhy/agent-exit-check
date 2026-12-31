"""Produce the offline replay and the portable skill from reviewed sources."""

import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from replay import cases

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def read(name):
    return (ROOT / name).read_text(encoding="utf8")


def page():
    snapshots = [example.snapshot() for example in cases()]
    payload = json.dumps(snapshots, separators=(",", ":")).replace("<", "\\u003c")
    return (
        read("lab.html")
        .replace("/* styles */", read("lab.css"))
        .replace("/* logic */", read("lab.js"))
        .replace("__SNAPSHOTS__", payload)
    )


def build():
    html = page().encode("utf8")
    if "--check" in sys.argv:
        if html != read("index.html").encode("utf8"):
            raise SystemExit("Rebuild index.html with python build.py")
        return
    DIST.mkdir(exist_ok=True)
    (ROOT / "index.html").write_bytes(html)
    (DIST / "agent-exit-check.html").write_bytes(html)
    (DIST / "agent_exit_check.py").write_bytes(
        read("agent_exit_check.py").encode("utf8")
    )
    if "--page-only" in sys.argv:
        return
    with ZipFile(DIST / "agent-exit-check-skill.zip", "w") as archive:
        for name in (
            "SKILL.md",
            "LICENSE",
            "agent_exit_check.py",
            "replay.py",
            "pipeline.py",
        ):
            entry = ZipInfo("agent-exit-check/" + name, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, read(name))


if __name__ == "__main__":
    build()
