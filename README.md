# Agent Exit Check · Codex and Claude Code handoff checks

**Should the next agent start?** Check a Codex or Claude Code handoff using the worker's actual exit, its structured response and an independent test of the artifact.

[Try 16 cases](https://abdallah-mosulhy.github.io/agent-exit-check/) · [Single Python file](https://github.com/abdallah-mosulhy/agent-exit-check/releases/download/v1.0.0/agent_exit_check.py) · [Agent Skill ZIP](https://github.com/abdallah-mosulhy/agent-exit-check/releases/download/v1.0.0/agent-exit-check-skill.zip) · [Offline replay](https://github.com/abdallah-mosulhy/agent-exit-check/releases/download/v1.0.0/agent-exit-check.html) · [العربية](README.ar.md) · [More examples](https://abdallah-mosulhy.github.io/kitfold-html/examples.html)

[![Exit code 0 → Check permission events → Review denial](walkthrough.gif)](https://abdallah-mosulhy.github.io/agent-exit-check/)

Reports of a [denied Claude Code tool](https://github.com/anthropics/claude-code/issues/90578), an [interrupted print run](https://github.com/anthropics/claude-code/issues/40432) and a [failed command inside Codex](https://github.com/openai/codex/issues/15536) share a complication. The outer process can return zero. This checker makes the decision to continue explicit.

[![A zero-exit worker with a denied permission goes to review.](preview.png)](https://abdallah-mosulhy.github.io/agent-exit-check/)

## Run in 10 seconds

Download [agent_exit_check.py](https://github.com/abdallah-mosulhy/agent-exit-check/releases/download/v1.0.0/agent_exit_check.py) and run it with Python 3.10 or newer. The checker uses only the standard library and runs offline.

```sh
python agent_exit_check.py demo
```

Both simulated workers exit zero and have a passing external check. The clean result advances. The denied tool goes to review.

| Check exit | Route | What your runner should do |
| ---: | --- | --- |
| 0 | `pass` | Continue with the verified artifact |
| 1 | `block` | Stop on failure, malformed capture or missing evidence in the receipt |
| 3 | `review` | Hold for inspection, including a skipped verifier or a failed command followed by a successful retry |
| 2 | Input error | Check usage, ID and capture path |

Only advance on a successful **check** command with a valid `pass` decision. The `demo` and `schema` commands do not approve work.

## Connect an existing worker

Generate a different receipt schema for each attempt. Use an ID from your runner, independent of the worker. Keep the expected ID outside worker output. The example uses `docs.17`.

```sh
python agent_exit_check.py schema docs.17 > receipt.schema.json
```

The worker returns a small JSON object with these three fields.

```json
{"attempt":"docs.17","outcome":"complete","summary":"Updated both examples."}
```

Allowed outcomes are `complete`, `blocked` and `needs_review`. The summary must contain text. Extra receipt keys and duplicate JSON keys are rejected.

### Capture stdout

Choose one existing, authorized invocation. These examples use Bash. Running your provider CLI may consume your account quota. The offline examples below never invoke either provider.

```bash
# Codex
worker_rc=0
codex exec --json --output-schema receipt.schema.json "$task" > worker.capture || worker_rc=$?
```

```bash
# Claude Code
worker_rc=0
claude -p --output-format json --json-schema "$(cat receipt.schema.json)" "$task" > worker.capture || worker_rc=$?
```

Set `task` to the delegated task and ask for the receipt. Capture a single invocation per private file, keep stderr separate and avoid reusing a filename across concurrent runs. Never commit raw captures. Take the worker status immediately, before another process can overwrite it.

### Gate the next step

Set `provider` to `codex` or `claude`. Replace the test below with a trusted check that covers the exact artifact. Omit `--verify-exit` when the check did not run. The checker will hold the handoff.

```bash
verify_rc=0
python -m unittest tests.test_examples > verifier.log 2>&1 || verify_rc=$?

python agent_exit_check.py check "$provider" worker.capture \
  --attempt docs.17 --worker-exit "$worker_rc" --verify-exit "$verify_rc"
```

Use `-` as the capture path for stdin. The report omits prompts, summaries, command text, paths from captures, IDs and tool arguments. The following is a typical result.

```json
{"events":1,"provider":"claude","reasons":["permissions_denied"],"route":"review","verify_exit":0,"worker_exit":0}
```

### Python API

```python
from agent_exit_check import check


def ready(stdout_bytes, worker_returncode, test_returncode, expected_attempt):
    decision = check(
        stdout_bytes,
        provider="codex",
        attempt=expected_attempt,
        worker_exit=worker_returncode,
        verify_exit=test_returncode,
    )
    return decision.route == "pass"
```

Read [pipeline.py](pipeline.py) for a runnable builder → test → reviewer example. The two agent outputs are simulated. A separate Python process checks an actual file. An incorrect sum prevents the reviewer from starting even though the builder reports success.

## What gets checked

| Input | Required evidence | Example reasons to hold |
| --- | --- | --- |
| [Codex exec JSONL](https://developers.openai.com/codex/noninteractive/) | One thread and turn, no unfinished items, final completed agent message with the receipt, terminal completion | Failed commands, unresolved child state, unknown item kinds, ambiguous MCP results |
| [Claude Code JSON](https://code.claude.com/docs/en/cli-reference) | One success result, `is_error: false`, matching [structured_output](https://code.claude.com/docs/en/agent-sdk/structured-outputs), no contradictory terminal failure | Missing or nonempty denial list, queued work, deferred tools, stop reason other than `end_turn` |
| Both | Matching attempt, explicit completion, successful worker and independent verifier | Worker requests review or verifier missing |

Codex child states are tracked across calls. A running child followed by a completed wait can advance. A reported child error stays visible. A failed command may be a normal probe, so a later success leaves the result open for review. For Claude Code, a missing `terminal_reason` is accepted for compatibility. An explicit reason other than `completed` blocks. A `tool_use` stop may be legitimate in some versions. Inspect it even if structured output exists.

The checker accepts one UTF-8 capture of up to 8 MiB and up to 20,000 JSONL events. It rejects concatenated turns. It does not parse saved session histories, interleaved output, ANSI logs or Claude stream JSON. Reference formats include the [Codex event definitions](https://github.com/openai/codex/blob/main/codex-rs/exec/src/exec_events.rs) and [Claude SDK result fields](https://code.claude.com/docs/en/agent-sdk/typescript).

**Limits.** The attempt ID catches mix-ups only when your runner gives each try a unique ID. The checker trusts your capture and process statuses. It cannot authenticate a log, verify what a worker actually did, detect an unreported denial or judge the quality of tests. Protect the verifier and its inputs, and use the same artifact for verification and handoff. Check installed CLI behavior before enabling automatic advancement.

## Reproduce the evaluation

From a checkout, run the following without accounts or keys.

```sh
python -m unittest
python replay.py
python pipeline.py
python build.py --check
```

The 16 [synthetic scenarios](replay.py) have hand-assigned expected routes. An exit-only policy advances 15, including 12 that the fixture policy holds. Agent Exit Check advances 3, sends 5 to review and blocks 8. The examples exercise selected failure modes. They do not estimate production accuracy or measure improvement in any model. Live provider calls were not used for this evaluation.

The [interactive replay](https://abdallah-mosulhy.github.io/agent-exit-check/) embeds 48 decisions generated by the Python checker, one for every scenario and external test setting. Run `python build.py` to regenerate it and the skill archive. The optional `node browser.cjs` regression suite uses Playwright with Chromium, Firefox and WebKit installed. Set `CHROME_CHANNEL=chrome` to use local Chrome.

To use the [skill](SKILL.md), extract the release ZIP into your agent's skills directory, preserving the `agent-exit-check/` folder. Ask it to inspect a captured job using the ID and test exit recorded by the runner.

For persistent task ownership and approval after review, see [Delegate Latch](https://github.com/abdallah-mosulhy/delegate-latch).

[MIT license](LICENSE). Please use minimal synthetic captures for bug reports.

## Related tools

- [Delegate Latch](https://github.com/abdallah-mosulhy/delegate-latch) — Give one agent the task. See when another needs to review it again.
- [Superpowers Evidence](https://github.com/abdallah-mosulhy/superpowers-evidence) — Check an agent’s completion claims against the actual Git diff.
