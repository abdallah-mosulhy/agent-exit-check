---
name: agent-exit-check
description: Verify a delegated Codex exec JSONL or Claude Code headless JSON result before advancing a workflow. Use for silent zero exits, missing results, stale retries, partial tool failures, pending child agents, CI gates and builder-to-reviewer handoffs.
license: MIT
---

# Agent Exit Check

Use the adjacent `agent_exit_check.py` with Python 3.10+. Resolve files relative to the folder containing this skill. No network access or provider login is needed for verification.

## Define success before delegation

1. Identify the expected artifact, owner and independently runnable verification for the task. Require a fresh attempt ID for each try. Use a non-sensitive ID such as a job identifier followed by a retry counter.
2. Run `python agent_exit_check.py schema docs.17` with the actual ID. Supply the schema to an already authorized worker invocation using the runner's structured-output support. Ask it to return `complete`, `blocked` or `needs_review` plus a concise summary. The worker cannot supply its own verifier result.
3. Use separate private files or pipes for each worker's stdout and stderr. Capture the true worker process exit immediately. Keep untrusted output out of shell commands, prompts and CI annotations. Do not read unrelated session files or change permissions to resolve a denial.

## Inspect a captured run

- Confirm it is one invocation of Codex exec with JSONL or one final Claude Code result object with structured output. Keep each worker and retry separate. When a historical run has no matching receipt, report insufficient evidence. Never fabricate one from a transcript.
- Run a trusted independent check of the exact artifact being handed off. Record its process exit. Omit `--verify-exit` if the check did not run. Never substitute zero for missing evidence.
- Invoke the following command with the corresponding provider, capture, expected ID and observed exit codes. Both zeros here are example values.

```sh
python agent_exit_check.py check codex worker.capture --attempt docs.17 --worker-exit 0 --verify-exit 0
```

## Decide

- **0 / pass** permits the next previously authorized step for this artifact. Confirm the work has not changed since the verification.
- **1 / block** stops the handoff. Report the reason codes. Check failures and capture completeness before considering a fresh attempt.
- **3 / review** holds the handoff even when the process exited zero. Inspect denials, unresolved children, prior command failures and the quality of the verifier. Do not retry blindly.
- **2 / usage or input error**, unexpected exit, invalid output or unavailable worker status means the workflow cannot advance. Resolve the input problem first.

Report the worker exit, independent check, route and reason codes. Keep raw stdout, file contents and tool arguments private. The checker cannot detect every silent denial, a fabricated log or an inadequate test.

## Practice offline

Run `python replay.py` to check the expected decisions for 16 synthetic cases. Run `python pipeline.py` for a simulated Codex builder and Claude reviewer with a real, separate total check. To assess agent behavior, have it handle previously unseen captures with independently assigned decisions. Track incorrect advances, unnecessary holds and correct reason codes separately. The included cases measure the checker only.
