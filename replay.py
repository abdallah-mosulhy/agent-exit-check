"""Deterministic synthetic delegation cases. No CLI accounts, model calls or stored sessions."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from agent_exit_check import check

ATTEMPT = "docs.17"
TICKET = {"attempt": ATTEMPT, "outcome": "complete", "summary": "Updated the examples."}


def claude(**overrides):
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "stop_reason": "end_turn",
            "terminal_reason": "completed",
            "permission_denials": [],
            "structured_output": TICKET,
            **overrides,
        },
        indent=2,
    )


def codex(*items, ticket=None, terminal=True):
    rows = [{"type": "thread.started", "thread_id": "local"}, {"type": "turn.started"}]
    for index, item in enumerate(items):
        rows.append({"type": "item.completed", "item": {"id": f"i{index}", **item}})
    rows.append(
        {
            "type": "item.completed",
            "item": {
                "id": "answer",
                "type": "agent_message",
                "phase": "final_answer",
                "text": json.dumps(ticket if ticket is not None else TICKET),
            },
        }
    )
    if terminal:
        rows.append(
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 12, "output_tokens": 16},
            }
        )
    return "\n".join(json.dumps(row) for row in rows)


@dataclass(frozen=True)
class Scenario:
    title: str
    explanation: str
    provider: str
    capture: str
    expected: str
    worker_exit: int = 0
    verify_exit: int | None = 0

    def evaluate(self, verifier):
        return check(
            self.capture.encode(),
            provider=self.provider,
            attempt=ATTEMPT,
            worker_exit=self.worker_exit,
            verify_exit=verifier,
        )

    def snapshot(self):
        return {
            **asdict(self),
            "decisions": [asdict(self.evaluate(code)) for code in (None, 0, 1)],
        }


def cases():
    failed_command = {"type": "command_execution", "exit_code": 1, "status": "failed"}
    ok_command = {"type": "command_execution", "exit_code": 0, "status": "completed"}
    child = {
        "type": "collab_tool_call",
        "status": "completed",
        "receiver_thread_ids": ["writer"],
    }

    def wait(status):
        return {**child, "agents_states": {"writer": {"status": status}}}

    return [
        Scenario(
            "Permission denied",
            "The worker reported success. A denied read still needs inspection, even if a separate test passed.",
            "claude",
            claude(
                permission_denials=[
                    {"tool_name": "Read", "tool_input": {"file_path": "sample.md"}}
                ]
            ),
            "review",
        ),
        Scenario(
            "Stale attempt",
            "The worker answered an earlier attempt. Reusing a passing test cannot fix the ID mismatch.",
            "codex",
            codex(ticket={**TICKET, "attempt": "docs.16"}),
            "block",
        ),
        Scenario(
            "Retry succeeded",
            "The second command succeeded. The capture cannot prove that it repaired the first failure.",
            "codex",
            codex(failed_command, ok_command),
            "review",
        ),
        Scenario(
            "Missing last event",
            "A complete-looking message arrived, but the capture ended before the terminal event.",
            "codex",
            codex(terminal=False),
            "block",
        ),
        Scenario(
            "Interrupted tool",
            "The process returned zero during a tool call. There is no structured receipt.",
            "claude",
            claude(
                stop_reason="tool_use",
                terminal_reason=None,
                structured_output=None,
                result="",
            ),
            "block",
        ),
        Scenario(
            "Cancelled turn",
            "The terminal reason records cancellation despite an otherwise successful result.",
            "claude",
            claude(terminal_reason="aborted_tools"),
            "block",
        ),
        Scenario(
            "Child still running",
            "The collaboration call finished, but the last known state of the delegated writer was running.",
            "codex",
            codex(wait("running")),
            "review",
        ),
        Scenario(
            "Child completed",
            "A later wait confirms completion of the same child. The worker supplied the right attempt.",
            "codex",
            codex(wait("running"), wait("completed")),
            "pass",
        ),
        Scenario(
            "Wrong artifact",
            "A well-formed worker report cannot override a failing independent test.",
            "codex",
            codex(ok_command),
            "block",
            verify_exit=1,
        ),
        Scenario(
            "Verifier skipped",
            "Only the worker was checked. A missing independent result keeps this out of the automatic path.",
            "claude",
            claude(),
            "review",
            verify_exit=None,
        ),
        Scenario(
            "Clean receipt",
            "The structured result matches this attempt with no reported denials. Check the test result before continuing.",
            "claude",
            claude(),
            "pass",
        ),
        Scenario(
            "Worker crashed",
            "The process failed after writing its final message. The actual worker exit takes precedence.",
            "codex",
            codex(),
            "block",
            worker_exit=2,
        ),
        Scenario(
            "Explicit blocker",
            "The worker reported that a dependency was missing. Its outcome blocks the next task.",
            "claude",
            claude(
                structured_output={
                    **TICKET,
                    "outcome": "blocked",
                    "summary": "No input.",
                }
            ),
            "block",
        ),
        Scenario(
            "No denial data",
            "A missing permission log means the runner cannot tell whether tools were denied.",
            "claude",
            claude(permission_denials=None),
            "review",
        ),
        Scenario(
            "Clean command",
            "One completed command, one structured result, a terminal event and the matching attempt.",
            "codex",
            codex(ok_command),
            "pass",
        ),
        Scenario(
            "Ambiguous JSON",
            "The receipt appears twice under the same key. Relying on whichever value was last is unsafe.",
            "claude",
            claude().replace(
                '"structured_output":',
                '"structured_output": null, "structured_output":',
            ),
            "block",
        ),
    ]


def main():
    baseline = checked = disagreements = 0
    fixtures = cases()
    for fixture in fixtures:
        baseline_pass = fixture.worker_exit == 0
        actual = fixture.evaluate(fixture.verify_exit)
        baseline += int(baseline_pass and fixture.expected != "pass")
        checked += int(actual.route == "pass" and fixture.expected != "pass")
        disagreements += int(fixture.expected != actual.route)
        print(
            f"{fixture.title:23} exit={fixture.worker_exit}  expected={fixture.expected:6}  observed={actual.route:6}"
        )
    print(f"{len(fixtures)} synthetic cases, {disagreements} route mismatches")
    print(
        f"Unexpected advances under the fixture policy: exit only {baseline}, checked {checked}"
    )
    return int(disagreements > 0)


if __name__ == "__main__":
    raise SystemExit(main())
