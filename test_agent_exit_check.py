import json
import subprocess
import sys
import unittest
from pathlib import Path

from agent_exit_check import MAX_BYTES, check, schema

CASE = "worker-89"
PRIVATE = "sample RAW text must not appear"


def receipt(**values):
    return {"attempt": CASE, "outcome": "complete", "summary": PRIVATE, **values}


def claude(**values):
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "permission_denials": [],
            "stop_reason": "end_turn",
            "structured_output": receipt(),
            **values,
        }
    ).encode()


def item(label="command_execution", key="i0", event="completed", **attrs):
    return {"type": "item." + event, "item": {"id": key, "type": label, **attrs}}


def codex(*events, payload=None, phase="final_answer", terminal="turn.completed"):
    msg = item(
        "agent_message",
        "last",
        text=json.dumps(receipt() if payload is None else payload),
        phase=phase,
    )
    rows = [
        {"type": "thread.started", "thread_id": "fake-1"},
        {"type": "turn.started"},
        *events,
        msg,
    ]
    if terminal:
        rows.append({"type": terminal})
    return b"\n".join(json.dumps(row).encode() for row in rows)


def audit(data, provider="codex", **kwargs):
    return check(
        data,
        **{
            "provider": provider,
            "attempt": CASE,
            "worker_exit": 0,
            "verify_exit": 0,
            **kwargs,
        },
    )


class Checks(unittest.TestCase):
    def test_contract(self):
        out = schema(CASE)
        self.assertFalse(out["additionalProperties"])
        self.assertEqual(out["properties"]["attempt"]["enum"], [CASE])
        self.assertEqual(set(out["required"]), set(receipt()))
        for attempt in ("", "a\n", "../log", "x" * 97):
            with self.assertRaises(ValueError):
                schema(attempt)

    def test_codex(self):
        data = codex(item(event="started"), item(status="completed", exit_code=0))
        decision = audit(b"\xef\xbb\xbf" + data.replace(b"\n", b"\r\n"))
        self.assertEqual(decision.events, 6)
        self.assertEqual(decision.exit_code, 0)
        self.assertNotIn(PRIVATE, str(decision))

    def test_claude(self):
        self.assertEqual(audit(claude(), "claude").exit_code, 0)

    def test_nonzero_worker(self):
        self.assertEqual(audit(codex(), worker_exit=8).route, "block")

    def test_independent_verification(self):
        self.assertEqual(audit(codex(), verify_exit=None).exit_code, 3)
        self.assertEqual(audit(codex(), verify_exit=1).exit_code, 1)

    def test_attempt_mismatch(self):
        self.assertIn("attempt_mismatch", audit(codex(), attempt="new-run").reasons)

    def test_worker_blocked(self):
        self.assertIn(
            "worker_blocked", audit(codex(payload=receipt(outcome="blocked"))).reasons
        )

    def test_worker_review(self):
        self.assertEqual(
            audit(
                claude(structured_output=receipt(outcome="needs_review")), "claude"
            ).route,
            "review",
        )

    def test_prompt_text(self):
        self.assertEqual(audit(codex(payload={"result": "success"})).route, "block")
        self.assertEqual(
            audit(
                claude(result=json.dumps(receipt()), structured_output=None), "claude"
            ).route,
            "block",
        )

    def test_stale_earlier_message(self):
        earlier = item("agent_message", "p", text=json.dumps(receipt()))
        self.assertEqual(
            audit(codex(earlier, payload=receipt(summary=" "))).route, "block"
        )

    def test_intermediate_failure(self):
        result = audit(codex(item(status="failed", exit_code=1)))
        self.assertEqual(result.route, "review")
        self.assertIn("command_not_clean", result.reasons)

    def test_activity_after_message(self):
        lines = codex().splitlines()
        lines.insert(-1, json.dumps(item(status="completed", exit_code=0)).encode())
        self.assertIn("activity_after_message", audit(b"\n".join(lines)).reasons)

    def test_unsuccessful_claude(self):
        for flags in (
            {"is_error": True},
            {"is_error": 0},
            {"subtype": "error_max_turns"},
        ):
            self.assertEqual(audit(claude(**flags), "claude").route, "block")

    def test_failed_tool(self):
        mcp = item("mcp_tool_call", status="completed", result={"isError": True})
        self.assertEqual(audit(codex(mcp)).route, "review")

    def test_truncated(self):
        self.assertIn("missing_terminal", audit(codex(terminal=None)).reasons)

    def test_unfinished(self):
        self.assertIn("unfinished_items", audit(codex(item(event="started"))).reasons)

    def test_failed_turn(self):
        self.assertEqual(audit(codex(terminal="turn.failed")).route, "block")

    def test_nonfinal(self):
        self.assertIn("nonfinal_message", audit(codex(phase="commentary")).reasons)

    def test_two_turns(self):
        self.assertIn("events_after_terminal", audit(codex() + b"\n" + codex()).reasons)

    def test_event_conflict(self):
        self.assertIn("item_conflict", audit(codex(item(), item())).reasons)

    def test_permission_denial(self):
        denied = claude(
            permission_denials=[{"tool_name": "Read", "tool_input": PRIVATE}]
        )
        result = audit(denied, "claude")
        self.assertEqual(result.route, "review")
        self.assertNotIn(PRIVATE, repr(result))

    def test_missing_denial_data(self):
        self.assertIn(
            "denials_unknown", audit(claude(permission_denials=None), "claude").reasons
        )

    def test_interrupted_claude(self):
        d = audit(
            claude(stop_reason="tool_use", structured_output=None, result=""), "claude"
        )
        self.assertEqual(d.route, "block")
        self.assertIn("stop_reason_unconfirmed", d.reasons)

    def test_terminal_contradiction(self):
        for reason in ("max_turns", "aborted_tools", "aborted_streaming", "other"):
            d = audit(claude(terminal_reason=reason), "claude")
            self.assertIn("terminal_not_completed", d.reasons)
            self.assertEqual(d.exit_code, 1)

    def test_deferred_and_pending_work(self):
        for flags in (
            {"deferred_tool_use": {}},
            {"queued_turn_count": 1},
            {"stop_reason": "tool_deferred"},
            {"stop_reason": None},
        ):
            self.assertEqual(audit(claude(**flags), "claude").exit_code, 3)

    def test_legacy_completion(self):
        self.assertEqual(audit(claude(terminal_reason=None), "claude").exit_code, 0)

    def test_api_error(self):
        self.assertEqual(audit(claude(api_error_status=429), "claude").exit_code, 1)

    def test_incomplete_child(self):
        for state in ("errored", "pending_init", "running", "interrupted", "not_found"):
            op = item(
                "collab_tool_call",
                receiver_thread_ids=["r"],
                agents_states={"r": {"status": state}},
                status="completed",
            )
            self.assertEqual(audit(codex(op)).route, "review")

    def test_wait_for_child(self):
        def update(key, status):
            return item(
                "collab_tool_call",
                key,
                receiver_thread_ids=["r"],
                agents_states={"r": {"status": status}},
                status="completed",
            )

        self.assertEqual(
            audit(codex(update("spawn", "running"), update("wait", "completed"))).route,
            "pass",
        )
        self.assertEqual(
            audit(codex(update("spawn", "errored"), update("wait", "completed"))).route,
            "review",
        )

    def test_activity_interrupted(self):
        self.assertEqual(
            audit(codex(item("sub_agent_activity", kind="interrupted"))).route, "review"
        )

    def test_codex_terminal_contradiction(self):
        data = codex(terminal=None) + b'\n{"type":"turn.completed","error":{}}'
        self.assertEqual(audit(data).route, "block")

    def test_event_limit(self):
        prefix = b'{"type":"thread.started","thread_id":"a"}\n{"type":"turn.started"}\n'
        lines = (
            b'{"type":"item.updated","item":{"id":"q","type":"reasoning"}}\n' * 20000
        )
        self.assertIn("event_limit", audit(prefix + lines).reasons)

    def test_duplicate_in_inner_payload(self):
        data = codex().replace(
            b'\\"attempt\\"', b'\\"attempt\\":\\"old\\",\\"attempt\\"'
        )
        self.assertIn("duplicate_key", audit(data).reasons)

    def test_invalid_captures(self):
        for data in (
            b"",
            b"not json",
            b"[]",
            b'{"type":"a","type":"b"}',
            b"\xff",
            b'{"total":1e999}',
            b"[" * 2048 + b"]" * 2048,
        ):
            with self.subTest(prefix=data[:16]):
                self.assertEqual(audit(data).route, "block")

    def test_byte_limit(self):
        self.assertIn("byte_limit", audit(codex() + b" " * MAX_BYTES).reasons)

    def test_exit_boolean_is_invalid(self):
        with self.assertRaises(ValueError):
            audit(codex(), worker_exit=False)

    def test_cli(self):
        exe = Path(__file__).with_name("agent_exit_check.py")
        args = [
            sys.executable,
            "-B",
            str(exe),
            "check",
            "claude",
            "-",
            "--worker-exit",
            "0",
            "--attempt",
            CASE,
        ]
        for flags, status in (
            ([], 3),
            (["--verify-exit", "1"], 1),
            (["--verify-exit", "0"], 0),
        ):
            ran = subprocess.run(
                args + flags, check=False, input=claude(), capture_output=True
            )
            self.assertEqual(ran.returncode, status, ran.stderr)
            self.assertNotIn(PRIVATE.encode(), ran.stdout + ran.stderr)
            self.assertEqual(json.loads(ran.stdout)["provider"], "claude")


if __name__ == "__main__":
    unittest.main()
