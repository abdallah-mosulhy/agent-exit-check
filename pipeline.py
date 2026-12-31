"""Offline example. Simulate a Codex builder, a separate test and a Claude reviewer."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_exit_check import check
from replay import ATTEMPT, TICKET, claude, codex


def demo(bad_artifact=False, denied=False):
    # The simulated worker always writes a success receipt, even for an incorrect sum.
    with TemporaryDirectory() as folder:
        artifact = Path(folder) / "total.txt"
        worker = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "from pathlib import Path\nimport sys\nPath('total.txt').write_text(sys.argv[1])\nprint(sys.argv[2])",
                "29" if bad_artifact else "30",
                codex(ticket={**TICKET, "summary": "Added ten and twenty."}),
            ],
            cwd=folder,
            check=False,
            capture_output=True,
            timeout=10,
        )
        # Only trusted code is executed here. Read the artifact strictly as data.
        verifier = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "from pathlib import Path\nraise SystemExit(int(Path('total.txt').read_bytes() != b'30'))",
            ],
            cwd=folder,
            check=False,
            capture_output=True,
            timeout=10,
        )
        build = check(
            worker.stdout,
            provider="codex",
            attempt=ATTEMPT,
            worker_exit=worker.returncode,
            verify_exit=verifier.returncode,
        )
        if build.route != "pass":
            return build, None

        # The reviewer gets the artifact, never a command from the build transcript.
        received = artifact.read_bytes()
        review_id = "review.18"
        receipt = {
            "attempt": review_id,
            "outcome": "complete" if received == b"30" else "blocked",
            "summary": "Checked the sum.",
        }
        review = claude(
            structured_output=receipt,
            permission_denials=[{"tool_name": "Read"}] if denied else [],
        )
        result = check(
            review.encode(),
            provider="claude",
            attempt=review_id,
            worker_exit=0,
            verify_exit=int(received != str(sum((10, 20))).encode()),
        )
        return build, result


def main():
    for name, bad, denied in [
        ("incorrect total", True, False),
        ("reviewer denied", False, True),
        ("clean", False, False),
    ]:
        build, review = demo(bad, denied)
        print(
            json.dumps(
                {
                    "example": name,
                    "builder_exit": build.worker_exit,
                    "test_exit": build.verify_exit,
                    "builder_route": build.route,
                    "reviewer_route": review.route if review else "skipped",
                }
            )
        )


if __name__ == "__main__":
    main()
