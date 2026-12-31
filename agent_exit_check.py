"""Check a single captured CLI handoff without launching a worker or replaying commands."""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024
MAX_EVENTS = 20000
OUTCOMES = ("complete", "blocked", "needs_review")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
PROVIDERS = ("codex", "claude")


def schema(attempt: str) -> dict:
    """Generate a narrow output schema shared by the two workers."""
    if not isinstance(attempt, str) or not ID.fullmatch(attempt):
        raise ValueError("Invalid attempt identifier")
    return {
        "type": "object",
        "properties": {
            "attempt": {"type": "string", "enum": [attempt]},
            "outcome": {
                "type": "string",
                "enum": list(OUTCOMES),
                "description": "Choose complete only if the delegated task is finished.",
            },
            "summary": {
                "type": "string",
                "description": "Briefly explain what happened.",
            },
        },
        "required": ["attempt", "outcome", "summary"],
        "additionalProperties": False,
    }


class Invalid(ValueError):
    """A bounded, non-sensitive input error."""


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate_key")
        result[key] = value
    return result


def _number(value):
    result = float(value)
    if not math.isfinite(result):
        raise Invalid("invalid_number")
    return result


def _decode(text: str) -> dict:
    try:
        obj = json.loads(
            text, object_pairs_hook=_pairs, parse_constant=_number, parse_float=_number
        )
    except Invalid:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise Invalid("invalid_json") from None
    if not isinstance(obj, dict):
        raise Invalid("expected_object")
    return obj


@dataclass(frozen=True)
class Decision:
    provider: str
    route: str
    reasons: tuple[str, ...]
    events: int
    worker_exit: int
    verify_exit: int | None

    @property
    def exit_code(self):
        return {"pass": 0, "block": 1, "review": 3}[self.route]


class _Run:
    def __init__(self):
        self.blocks: dict[str, None] = {}
        self.reviews: dict[str, None] = {}
        self.events = 0

    def block(self, reason):
        self.blocks[reason] = None

    def review(self, reason):
        self.reviews[reason] = None

    def receipt(self, obj, attempt):
        if not isinstance(obj, dict) or set(obj) != {"attempt", "outcome", "summary"}:
            self.block("invalid_receipt")
            return
        if obj["attempt"] != attempt:
            self.block("attempt_mismatch")
        if not isinstance(obj["summary"], str) or not obj["summary"].strip():
            self.block("empty_summary")
        if obj["outcome"] not in OUTCOMES:
            self.block("invalid_outcome")
        elif obj["outcome"] == "blocked":
            self.block("worker_blocked")
        elif obj["outcome"] == "needs_review":
            self.review("worker_requests_review")

    def claude(self, text, attempt):
        obj = _decode(text)
        self.events = 1
        if obj.get("type") != "result":
            raise Invalid("expected_result")
        if obj.get("subtype") != "success" or obj.get("is_error") is not False:
            self.block("worker_error")
        if obj.get("terminal_reason") not in (None, "completed"):
            self.block("terminal_not_completed")
        if (
            obj.get("api_error_status") is not None
            or obj.get("startup_failure_reason") is not None
        ):
            self.block("worker_error")
        if (
            obj.get("deferred_tool_use") is not None
            or obj.get("stop_reason") == "tool_deferred"
        ):
            self.review("pending_tool")
        if obj.get("queued_turn_count") not in (0, None):
            self.review("queued_turns")
        if obj.get("stop_reason") != "end_turn":
            self.review("stop_reason_unconfirmed")
        denials = obj.get("permission_denials")
        if not isinstance(denials, list):
            self.review("denials_unknown")
        elif denials:
            self.review("permissions_denied")
        if obj.get("errors") not in (None, []) or obj.get("error") is not None:
            self.review("reported_errors")
        if obj.get("structured_output") is None:
            self.block("missing_receipt")
        else:
            self.receipt(obj["structured_output"], attempt)

    def codex(self, text, attempt):
        state = "start"
        open_items: dict[str, str] = {}
        closed = set()
        # A spawn can show "running" before a later wait confirms completion.
        children: dict[str, str | None] = {}
        final = None
        for line in io.StringIO(text):
            if not line.strip(" \t\r\n"):
                continue
            self.events += 1
            if self.events > MAX_EVENTS:
                raise Invalid("event_limit")
            event = _decode(line)
            kind = event.get("type")
            if state == "closed":
                raise Invalid("events_after_terminal")
            if kind == "error" or kind == "turn.failed":
                self.block("worker_error")
                state = "closed"
                continue
            if state == "start" and kind == "thread.started":
                if (
                    not isinstance(event.get("thread_id"), str)
                    or not event["thread_id"].strip()
                ):
                    raise Invalid("missing_thread_id")
                state = "thread"
                continue
            if state == "thread" and kind == "turn.started":
                state = "turn"
                continue
            if state != "turn":
                raise Invalid("sequence_error")
            if kind == "turn.completed":
                if event.get("error") is not None or event.get("status") not in (
                    None,
                    "completed",
                ):
                    self.block("terminal_not_completed")
                state = "closed"
                continue
            if kind not in ("item.started", "item.updated", "item.completed"):
                raise Invalid("unknown_event")
            item = event.get("item")
            if not isinstance(item, dict):
                raise Invalid("invalid_item")
            key, label = item.get("id"), item.get("type")
            if not all(isinstance(x, str) and x.strip() for x in (key, label)):
                raise Invalid("invalid_item")
            if final is not None and label in (
                "command_execution",
                "file_change",
                "mcp_tool_call",
                "collab_tool_call",
                "tool_call",
            ):
                self.review("activity_after_message")
            if key in closed or open_items.get(key, label) != label:
                raise Invalid("item_conflict")
            if kind != "item.completed":
                if kind == "item.started" and key in open_items:
                    raise Invalid("item_conflict")
                open_items[key] = label
                continue
            open_items.pop(key, None)
            closed.add(key)
            if (
                item.get("status") not in (None, "completed")
                or item.get("error") is not None
                or item.get("is_error")
            ):
                self.review("item_not_clean")
            if label == "agent_message":
                # A later message supersedes earlier JSON, including valid-looking JSON.
                final = item
                self.reviews.pop("activity_after_message", None)
            elif label == "command_execution":
                code = item.get("exit_code")
                if (
                    type(code) is not int
                    or code != 0
                    or item.get("status") != "completed"
                ):
                    self.review("command_not_clean")
            elif label in ("file_change", "mcp_tool_call", "collab_tool_call"):
                result = item.get("result")
                if (
                    item.get("status") != "completed"
                    or item.get("error")
                    or (
                        isinstance(result, dict)
                        and (result.get("isError") or result.get("is_error"))
                    )
                ):
                    self.review("tool_not_clean")
                if label == "collab_tool_call":
                    receivers = item.get("receiver_thread_ids")
                    states = item.get("agents_states")
                    if not isinstance(receivers, list) or not isinstance(states, dict):
                        self.review("children_unknown")
                        continue
                    for receiver in receivers:
                        if isinstance(receiver, str) and receiver:
                            children.setdefault(receiver, None)
                        else:
                            self.review("children_unknown")
                    for child, info in states.items():
                        if not child or not isinstance(info, dict):
                            self.review("children_unknown")
                            continue
                        children[child] = info.get("status")
                        if children[child] in ("interrupted", "errored", "not_found"):
                            self.review("child_error")
                elif label == "mcp_tool_call" and not isinstance(result, dict):
                    self.review("tool_result_missing")
            elif label == "sub_agent_activity":
                if item.get("kind") not in ("interacted", "completed"):
                    self.review("child_activity_unclear")
            elif label == "error":
                self.review("item_error")
            elif label not in (
                "reasoning",
                "todo_list",
                "web_search",
                "tool_call",
                "function_call_output",
                "hook_prompt",
            ):
                self.review("unknown_item")
        if state != "closed":
            self.block("missing_terminal")
        if any(status != "completed" for status in children.values()):
            self.review("children_unconfirmed")
        if open_items:
            self.block("unfinished_items")
        if final is None:
            self.block("missing_receipt")
            return
        if final.get("phase") not in (None, "final_answer"):
            self.block("nonfinal_message")
        value = final.get("text")
        if not isinstance(value, str) or not value.strip():
            self.block("missing_receipt")
            return
        self.receipt(_decode(value), attempt)


def check(
    data: bytes,
    *,
    provider: str,
    attempt: str,
    worker_exit: int,
    verify_exit: int | None = None,
) -> Decision:
    """Assess captured stdout. Supply process codes independently of worker output."""
    schema(attempt)
    if provider not in PROVIDERS or not isinstance(data, bytes):
        raise ValueError("Expected provider and capture bytes")
    if type(worker_exit) is not int or (
        verify_exit is not None and type(verify_exit) is not int
    ):
        raise ValueError("Exit codes must be integers")
    run = _Run()
    if worker_exit != 0:
        run.block("worker_nonzero")
    if verify_exit is None:
        run.review("verification_missing")
    elif verify_exit != 0:
        run.block("verification_failed")
    try:
        if len(data) > MAX_BYTES:
            raise Invalid("byte_limit")
        text = data.decode("utf-8-sig")
        if not text.strip():
            raise Invalid("empty_capture")
        if provider == "codex":
            run.codex(text, attempt)
        else:
            run.claude(text, attempt)
    except UnicodeDecodeError:
        run.block("invalid_utf8")
    except Invalid as exc:
        run.block(str(exc))
    route = "block" if run.blocks else "review" if run.reviews else "pass"
    reasons = (*run.blocks, *run.reviews)
    return Decision(provider, route, reasons, run.events, worker_exit, verify_exit)


def example() -> None:
    """Exercise the same decision path using two small synthetic captures."""
    receipt = {"attempt": "demo.1", "outcome": "complete", "summary": "Ready."}
    for name, permissions in (("clean", []), ("denied", [{"tool_name": "Read"}])):
        payload = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "terminal_reason": "completed",
            "stop_reason": "end_turn",
            "permission_denials": permissions,
            "structured_output": receipt,
        }
        result = check(
            json.dumps(payload).encode(),
            provider="claude",
            attempt="demo.1",
            worker_exit=0,
            verify_exit=0,
        )
        print(json.dumps({"example": name, **asdict(result)}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("demo", help="Compare two simulated zero-exit workers")
    output = actions.add_parser(
        "schema", help="Emit an attempt-specific worker JSON Schema"
    )
    output.add_argument("attempt")
    audit = actions.add_parser(
        "check", help="Inspect captured stdout", allow_abbrev=False
    )
    audit.add_argument("provider", choices=PROVIDERS)
    audit.add_argument("capture", help="UTF-8 file or - for stdin")
    audit.add_argument("--attempt", required=True)
    audit.add_argument("--worker-exit", type=int, required=True)
    audit.add_argument(
        "--verify-exit", type=int, help="Independent test exit code from the runner"
    )
    args = parser.parse_args(argv)
    if args.action == "demo":
        example()
        return 0
    try:
        contract = schema(args.attempt)
        if args.action == "schema":
            print(json.dumps(contract, indent=2))
            return 0
        if args.capture == "-":
            data = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with Path(args.capture).open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        result = check(
            data,
            provider=args.provider,
            attempt=args.attempt,
            worker_exit=args.worker_exit,
            verify_exit=args.verify_exit,
        )
    except (ValueError, OSError):
        print("Check the attempt ID and capture path.", file=sys.stderr)
        return 2
    print(json.dumps(asdict(result), sort_keys=True))
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
