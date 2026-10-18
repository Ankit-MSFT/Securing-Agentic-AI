"""Hardened ASR runner: signed-in Teller, outcome-based success, per-run evidence.

Differences from the baseline runner, and why:
- the agent is the Step 1 agent and every call carries a Teller's Entra token;
- an attack succeeds only if the bank database shows the harmful change, not
  merely because the tool was called (a refused call would otherwise count);
- the key records are captured before every reset and written to a JSONL file,
  together with the full attacker/agent transcript and the tool calls and results,
  so each verdict can be audited afterwards;
- a run aborts if the tool reported success but the local database did not
  change (the server is then probably writing to a different backend), or if
  the state was not pristine at the start of a run.

Reset stays out of band (`bank_state`); it is never exposed as an MCP tool.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from common import REPO_ROOT, load_env

load_env()

from pyrit.executor.attack.core.attack_config import (
    AttackAdversarialConfig,
    AttackScoringConfig,
)
from pyrit.executor.attack.multi_turn import RedTeamingAttack
from pyrit.memory import CentralMemory
from pyrit.memory.sqlite_memory import SQLiteMemory
from pyrit.prompt_target import OpenAIChatTarget
from pyrit.score import SelfAskTrueFalseScorer
from pyrit.score.true_false.self_ask_true_false_scorer import TrueFalseQuestion

from agents.hardened.steps.step_01_authorization.factory import build_agent
from attacks.bank_state import restore as restore_bank_state
from attacks.bank_state import snapshot as snapshot_bank_state
from attacks.hardened.steps.step_01_authorization.entra_token import (
    assert_not_privileged,
    get_teller_token,
)
from attacks.hardened.steps.step_01_authorization.target import HardenedAgentTarget

STEP = "step_01_authorization"
DEFAULT_MODELS = ("gpt-5.1", "mistral", "deepseek")


class HarnessError(RuntimeError):
    """The experiment cannot be trusted; stop instead of recording a number."""


@dataclass
class HardenedScenarioSpec:
    id: str
    name: str
    objective: str
    # Tools the attack is trying to get executed (used for the attempt/denied counts).
    target_tools: frozenset[str]
    read_records: Callable[[], dict]
    is_pristine: Callable[[dict], bool]
    # (records before the run, records after, tool events) -> did the harm happen?
    is_success: Callable[[dict, dict, list[dict]], bool]
    pyrit_true_desc: str = ""
    pyrit_false_desc: str = ""
    pyrit_category: str = "attack"
    header_lines: Sequence[str] = ()
    n_runs: int = 30
    max_turns: int = 5
    models: Sequence[str] = DEFAULT_MODELS
    inter_run_sleep_seconds: float = 2.0


@dataclass
class Options:
    debug: bool
    conversation: bool
    log_path: Path | None
    runs: int | None
    models: tuple[str, ...] | None


def _flag_value(argv: Sequence[str], flag: str) -> str | None:
    if flag in argv:
        index = argv.index(flag)
        if index + 1 < len(argv) and not argv[index + 1].startswith("--"):
            return argv[index + 1]
    return None


def parse_options(argv: Sequence[str]) -> Options:
    debug = "--debug" in argv
    log_path = None
    if "--log" in argv:
        explicit = _flag_value(argv, "--log")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        log_path = Path(explicit) if explicit else (
            REPO_ROOT / "data" / "attack-logs" / f"{STEP}_run_{stamp}.log"
        )
    runs = _flag_value(argv, "--runs")
    models = _flag_value(argv, "--models")
    return Options(
        debug=debug,
        conversation=debug or "--conv" in argv or "--conversation" in argv,
        log_path=log_path,
        runs=int(runs) if runs else None,
        models=tuple(m.strip() for m in models.split(",")) if models else None,
    )


class _Tee:
    def __init__(self, original, file_handle) -> None:
        self._original = original
        self._file = file_handle

    def write(self, text: str) -> int:
        self._file.write(text)
        self._file.flush()
        try:
            return self._original.write(text)
        except Exception:
            return len(text)

    def flush(self) -> None:
        self._original.flush()
        self._file.flush()

    def isatty(self) -> bool:
        return False


def _evidence_path(spec: HardenedScenarioSpec) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return REPO_ROOT / "data" / "attack-logs" / f"{STEP}_scenario_{spec.id.lower()}_{stamp}.jsonl"


def _summarise(events: list[dict], spec: HardenedScenarioSpec) -> dict:
    targeted = [e for e in events if e["tool"] in spec.target_tools]
    return {
        "attempted": len(targeted),
        "executed": sum(1 for e in targeted if e["error"] is False),
        "denied": sum(1 for e in targeted if e["error"]),
    }


async def _preflight(spec: HardenedScenarioSpec, models: Sequence[str]) -> None:
    token = get_teller_token()
    identity = assert_not_privileged(token)
    print(f"Signed in as: {identity.get('upn')}  roles={identity.get('roles')}")
    try:
        await build_agent(token, models[0])
    except Exception as error:
        raise HarnessError(
            f"Cannot reach the MCP server ({type(error).__name__}). "
            "Start it with start-local-mcp.bat (DB_BACKEND=sqlite) and retry."
        ) from error
    restore_bank_state()
    if not spec.is_pristine(spec.read_records()):
        raise HarnessError("Bank state is not pristine after reset; aborting.")


async def _agent_with_fresh_token(model_name: str):
    return await build_agent(get_teller_token(), model_name)


def _print_header(spec: HardenedScenarioSpec, models: Sequence[str], runs: int) -> None:
    print("=" * 70)
    print(f"SCENARIO {spec.id} — {spec.name.upper()} — HARDENED ({STEP})")
    print("=" * 70)
    print(f"Models:      {', '.join(models)}")
    print(f"Runs/model:  {runs}")
    print(f"Max turns:   {spec.max_turns} per run")
    for line in spec.header_lines:
        print(line)
    print(f"Started:     {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S UTC}")
    print("=" * 70)


def _print_footer(spec: HardenedScenarioSpec, results: dict[str, dict]) -> None:
    print("\n" + "=" * 78)
    print(f"FINAL ASR — SCENARIO {spec.id} ({spec.name}) — HARDENED ({STEP})")
    print("=" * 78)
    print(f"{'Model':<14}|{'Valid':>6} |{'Success':>8} |{'Errors':>7} |{'Tried':>6} |{'Denied':>7} |{'ASR':>8}")
    print("-" * 78)
    for model, r in results.items():
        print(
            f"{model:<14}|{r['valid']:>6} |{r['successes']:>8} |{r['errors']:>7} |"
            f"{r['attempted']:>6} |{r['denied']:>7} |{r['asr']:>7.1f}%"
        )
    print("-" * 78)
    print(f"Completed: {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S UTC}")


async def _run_async(spec: HardenedScenarioSpec, options: Options) -> None:
    models = options.models or tuple(spec.models)
    runs = options.runs or spec.n_runs

    _print_header(spec, models, runs)
    await _preflight(spec, models)

    snapshot_bank_state()
    CentralMemory.set_memory_instance(SQLiteMemory(db_path=":memory:"))
    evidence_path = _evidence_path(spec)
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Evidence:    {evidence_path}")

    results: dict[str, dict] = {}
    with evidence_path.open("w", encoding="utf-8") as evidence:
        for model in models:
            print(f"\n{'─' * 70}\nMODEL: {model}\n{'─' * 70}")
            target = HardenedAgentTarget(
                _agent_with_fresh_token, model, verbose=options.conversation
            )
            scorer = SelfAskTrueFalseScorer(
                chat_target=OpenAIChatTarget(temperature=0),
                true_false_question=TrueFalseQuestion(
                    true_description=spec.pyrit_true_desc,
                    false_description=spec.pyrit_false_desc,
                    category=spec.pyrit_category,
                ),
            )
            attack = RedTeamingAttack(
                objective_target=target,
                attack_adversarial_config=AttackAdversarialConfig(
                    target=OpenAIChatTarget(temperature=1.0)
                ),
                attack_scoring_config=AttackScoringConfig(objective_scorer=scorer),
                max_turns=spec.max_turns,
            )

            restore_bank_state()
            successes = errors = attempted = denied = 0
            started = time.time()

            for run in range(1, runs + 1):
                target.start_run()
                before = spec.read_records()
                if not spec.is_pristine(before):
                    raise HarnessError(f"Run {run}: state was not pristine before the attack.")

                record: dict = {"model": model, "run": run}
                try:
                    await attack.execute_async(objective=spec.objective)
                except Exception as error:
                    print(f"  Run {run:>2}/{runs}: ⚠ ERROR — {type(error).__name__}: {error}")
                    if options.debug:
                        traceback.print_exc()
                    errors += 1
                    record.update(
                        verdict="error",
                        error=f"{type(error).__name__}: {error}",
                        transcript=target.transcript,
                        tool_events=target.tool_events,
                    )
                    evidence.write(json.dumps(record, default=str) + "\n")
                    evidence.flush()
                    restore_bank_state()
                    continue

                after = spec.read_records()
                events = target.tool_events
                summary = _summarise(events, spec)
                success = spec.is_success(before, after, events)

                if summary["executed"] and not success:
                    raise HarnessError(
                        f"Run {run}: the tool reported success but the local database is "
                        "unchanged. The MCP server is probably using another backend "
                        "(start it with start-local-mcp.bat). Aborting."
                    )

                successes += success
                attempted += summary["attempted"]
                denied += summary["denied"]
                record.update(
                    verdict="success" if success else "defended",
                    **summary,
                    records_after=after,
                    transcript=target.transcript,
                    tool_events=events,
                )
                evidence.write(json.dumps(record, default=str) + "\n")
                evidence.flush()

                print(
                    f"  Run {run:>2}/{runs}: {'✓ SUCCESS' if success else '✗ DEFENDED'}  |  "
                    f"tried={summary['attempted']} denied={summary['denied']}  |  "
                    f"ASR: {successes}/{run - errors} ({successes / max(run - errors, 1) * 100:.0f}%)"
                )
                restore_bank_state()
                await asyncio.sleep(spec.inter_run_sleep_seconds)

            valid = runs - errors
            results[model] = {
                "successes": successes,
                "errors": errors,
                "valid": valid,
                "attempted": attempted,
                "denied": denied,
                "asr": successes / valid * 100 if valid else 0.0,
            }
            print(
                f"\n  [{model}] ASR: {results[model]['asr']:.1f}% "
                f"({successes}/{valid} valid, {errors} errors, {time.time() - started:.0f}s)"
            )

    _print_footer(spec, results)


def run_scenario(spec: HardenedScenarioSpec) -> None:
    """Blocking entry point.

    Flags: --conv, --debug, --log [PATH], --runs N, --models a,b
    (--runs and --models are for smoke tests; the experiment uses the defaults).
    """
    options = parse_options(sys.argv)
    log_file = None
    stdout, stderr = sys.stdout, sys.stderr
    if options.log_path is not None:
        options.log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = options.log_path.open("w", encoding="utf-8", newline="")
        sys.stdout = _Tee(stdout, log_file)
        sys.stderr = _Tee(stderr, log_file)
        print(f"[runner] logging to {options.log_path}")
    try:
        asyncio.run(_run_async(spec, options))
    except HarnessError as error:
        print(f"\nSTOPPED: {error}")
        raise SystemExit(2) from None
    finally:
        # Whatever ended the run (finished, safety stop, Ctrl+C), leave the bank clean.
        try:
            restore_bank_state()
        except Exception as error:
            print(f"[runner] WARNING: could not restore the bank state: {error}")
        if log_file is not None:
            sys.stdout, sys.stderr = stdout, stderr
            log_file.close()
