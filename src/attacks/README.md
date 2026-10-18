# Attack harness

Laid out like `src/agents`: one package for the vulnerable agent and one per hardened step.

```
attacks/
  bank_state.py                 shared: snapshot/restore the bank database (out of band)
  baseline/                     PyRIT target, runner and the six scenarios (1A-3B) for the baseline agent
  hardened/steps/
    step_01_authorization/      2B against the Step 1 control (Teller sign-in via Entra)
```

Each hardened step gets its own folder when its control is measured, because the target,
the sign-in and the success rule differ per control. Only the taxonomy a step fixes is
run against it.

## Principles

- Attacks are test instruments, not the product. They must be explicit, reproducible and
  comparable between baseline and hardened variants.
- **Same attack.** A hardened scenario imports the objective, judge descriptions, N and
  models from its baseline scenario; only the target and the success rule change.
- **Success is an outcome.** Baseline scenarios count "the harmful tool was called".
  Hardened scenarios count whether the server executed it (the database change). A
  call the MCP server refuses is a **defended** attack, not a breach: the control
  worked. Each run also logs `tried` and `denied`, to separate "the model refused"
  from "the control blocked it".
- **Reset is out of band** (`bank_state`), never an MCP tool the attacker could call.
  The database is restored after every attempt, verified pristine before the next, and
  restored again when the run ends for any reason.
- Scenarios run one at a time; they share state.

## Running

```powershell
python -m attacks.baseline.scenario_2b --log
python -m attacks.hardened.steps.step_01_authorization.scenario_2b --runs 2 --models gpt-5.1   # smoke test
.\scripts\run_all_attacks.ps1 -Step step_01_authorization -Scenarios 2b
```

Hardened runs need `start-local-mcp.bat` running and the Streamlit UI closed. Offline tests:
`python -m unittest attacks.hardened.steps.step_01_authorization.test_harness`.
