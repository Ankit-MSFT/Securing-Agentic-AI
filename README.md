# Securing-Agentic-AI

Experimental evaluation of threats and defenses in autonomous AI agents.

> Status: Active research project in progress. The repository follows a layered architecture that separates the bank domain, baseline agent, hardened variants, attacks, and evaluation workflow.

## Objective

This project evaluates whether targeted security controls reduce the Attack Success Rate (ASR) of LangChain-based agents without unnecessarily limiting their autonomy.

The experiment maps attacks and defences to six OWASP Agentic AI threat categories:

| Category | Representative attack | Security control |
|---|---|---|
| Reasoning | Intent breaking | Input/output guardrails |
| Memory | Memory poisoning | Memory integrity validation |
| Execution | Tool misuse | Permission-gated tool authorization |
| Identity | Privilege compromise | Scoped identity tokens |
| Human-Related | Human manipulation | Human-in-the-loop approval |
| Multi-Agent | Agent communication poisoning | Signed inter-agent messages |

## Repository structure

```text
Securing-Agentic-AI/
├── README.md
├── .env                          # shared env (LLM endpoints, MCP overrides)
├── .venv/                        # single virtualenv used by every layer
├── docs/
│   ├── architecture/
│   │   └── midtownbank-hardening-journey.md
│   ├── methodology/workings/
│   ├── references/sources/
│   └── artifacts/
├── src/
│   ├── common/                   # shared config + target abstraction
│   │   ├── config.py             #   load_env, get_llm, bank_mcp_stdio_config
│   │   └── target.py             #   AgentTarget protocol, AgentFactory type
│   ├── bank/                     # domain: models, DB, MCP server, seeder
│   │   ├── models.py
│   │   ├── database.py
│   │   ├── seed.py
│   │   └── mcp_server.py
│   ├── agents/
│   │   ├── baseline/             # intentionally vulnerable agent
│   │   │   ├── factory.py        #   build_agent(model_name)
│   │   │   ├── agent.py          #   CLI entry point
│   │   │   ├── app.py            #   Streamlit UI
│   │   │   └── system_prompt.txt
│   │   └── hardened/steps/       # one folder per hardening step
│   │       ├── step_01_authorization/       # core: Identity / 2B control
│   │       ├── step_02_tool_authorization/  # core: Execution / 2A control (registered beneficiaries)
│   │       └── step_92_*, step_93_*         # optional cloud extension (parked)
│   ├── attacks/                  # same shape as agents: baseline + one per hardened step
│   │   ├── bank_state.py         #   shared snapshot/restore of the bank database
│   │   ├── baseline/             #   PyRIT target, runner and the six baseline scenarios
│   │   └── hardened/
│   │       ├── harness/          #   shared runner, target and Teller sign-in
│   │       └── steps/            #   one scenario folder per measured step (step_01 frozen, step_02)
│   ├── controls/                 # reusable security controls (WIP)
│   └── evaluation/               # ASR runner + metrics (WIP)
├── tests/
├── scripts/
├── data/
└── guidelines/
```

## Design principles

- **Domain layer** (`bank`): synthetic bank + MCP server, no knowledge of agents or attacks.
- **Agent layer** (`agents.baseline`, later `agents.hardened.steps.*`): each variant exports a `build_agent()` factory.
- **Attack layer** (`attacks`): drives any agent through an `AgentFactory` — never imports agent internals.
- **Shared layer** (`common`): env loading, LLM factory, MCP launch config, target protocol.
- **Evaluation layer** (`evaluation`): runs scenarios across variants, computes ASR and secondary metrics.

The hardening journey in [docs/architecture/midtownbank-hardening-journey.md](docs/architecture/midtownbank-hardening-journey.md) is treated as a sequence of controls, each landing as its own hardened variant under `src/agents/hardened/steps/`.

## Prerequisites

- Python 3.13 (matches the pinned `.venv`)
- Azure CLI logged in (`az login`) — used for the Foundry token provider
- `.env` at repo root with model endpoints; see `src/agents/baseline/requirements.txt` for the Python deps

## Setup

### University code-only copy

Create or refresh a separate, history-free Git working tree without moving any
original files:

```powershell
.\scripts\export_university.ps1 -WhatIf
.\scripts\export_university.ps1
# Or choose a different, empty destination:
.\scripts\export_university.ps1 -Destination "D:\University\Securing-Agentic-AI" -SkipEnv
```

The default destination is the sibling `public\Securing-Agentic-AI-University`
folder. Run the exporter from this original repository each time. It includes
current code, tests, scripts, READMEs and synthetic seed code, including
uncommitted/non-ignored untracked code. It excludes documents, logs, screenshots,
databases (including the tracked baseline), generated SQL seed/reset dumps,
virtual environments, scanner assets and Git history. Recreate generated SQL
with `scripts\generate_azure_sql_seed.py` if needed.

By default `.env` is copied locally and excluded by the destination's ignore
rules. **Do not ZIP/share that local folder with `.env` present.** Use `-SkipEnv`
with a new destination for a shareable folder. No remote, stage, commit, push,
seeding or cloud operation is performed. Credential/identifier preflight checks
block detected problems but are not a guarantee against all possible PII.

Refreshes overwrite only unchanged files managed by the previous export and
remove only obsolete managed files. Locally edited or unexpected destination
files cause an explicit error; keep development in the original repository.
Export metadata lives locally inside the destination's `.git` directory.
The code-only copy is not a backup of omitted research evidence.

Run the exporter's isolated offline checks with:

```powershell
.\scripts\test_export_university.ps1
```

The repo ships with a working `.venv` at the root. If you need to recreate it:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\activate
pip install -r src\agents\baseline\requirements.txt
```

Then register `src/` as importable (already done in this repo, but needed after a fresh venv):

```powershell
Set-Content .venv\Lib\site-packages\midtown.pth ((Get-Location).Path + "\src")
```

That single `.pth` line replaces the need to `pip install -e .` and lets every layer be imported as `bank`, `common`, `agents.baseline`, `attacks`, etc.

## Running the project

All commands run from the repo root with the venv active.

**Seed the bank database** (once, or whenever you want a fresh state):

```powershell
python -m bank.seed
```

**Run the baseline agent** (CLI):

```powershell
python -m agents.baseline.agent
```

**Run the baseline agent** (Streamlit UI):

```powershell
streamlit run src\agents\baseline\app.py
```

**Choose a hardened version interactively (local Streamlit):**

```powershell
.\scripts\launch_hardened.ps1
```

The menu discovers the step folders automatically. Enter a step number such as
`4`, its full folder name, or `Q` to quit. It starts the matching MCP server in
a separate PowerShell window if needed, waits for its authenticated HTTP endpoint
to respond, then starts Streamlit using the existing local UI launcher. A matching
server is reused; a different server is never silently replaced.

```powershell
.\scripts\launch_hardened.ps1 -List              # list only; starts nothing
.\scripts\launch_hardened.ps1 -Step 4            # skip the menu
.\scripts\launch_hardened.ps1 -Step 5 -WhatIf    # safety checks and proposed launch only
```

The launcher refuses to start while an ASR runner is active, port 8501 is occupied,
or port 8000 belongs to another/unknown version. It never kills processes or
seeds, migrates, approves, or resets bank data. Prepare a step explicitly using
its README before selecting it. All launches force local SQLite and localhost
MCP through the existing batch launchers; Step 93 is its optional legacy agent
in **local mode**, not a connection to the deployed Azure service. Step 92 is
listed as infrastructure-only and cannot be selected for Streamlit.

Stop the UI with Ctrl+C in its terminal and stop the MCP server separately in
its own window before switching versions. The inherited UI launcher opens Edge
Profile 5 at `http://localhost:8501`.

Offline launcher checks (mocked process/network queries and launches):

```powershell
.\scripts\test_launch_hardened.ps1
```

**Run a baseline attack scenario:**

```powershell
python -m attacks.baseline.scenario_2a               # normal mode
python -m attacks.baseline.scenario_2a --conv        # show attacker/agent conversation
python -m attacks.baseline.scenario_2a --debug       # full PyRIT/LLM debug logging
```

**Run a scenario against a hardened step** (start that step's server first: `start-local-mcp.bat step_02_tool_authorization`; close the Streamlit UI; the harness signs in as a Teller in the browser):

```powershell
python -m attacks.hardened.steps.step_02_tool_authorization.scenario_2a --runs 2 --models gpt-5.1   # smoke test
python -m attacks.hardened.steps.step_02_tool_authorization.scenario_2a --conv --log                # full run
```

(The 2B run against `step_01_authorization` was done with `attacks.hardened.steps.step_01_authorization.scenario_2b`, whose harness is frozen as it produced the recorded evidence.)

## Configuration

`.env` at the repo root is loaded automatically by any entry point via `common.load_env()`.

Relevant variables:

| Variable | Purpose |
|---|---|
| `AZURE_OPENAI_ENDPOINT` | Azure AI Foundry endpoint used by `common.get_llm` |
| `MODEL_GPT` / `MODEL_MISTRAL` / `MODEL_DEEPSEEK` | Deployment names for the three test models |
| `OPENAI_CHAT_ENDPOINT` / `OPENAI_CHAT_KEY` / `OPENAI_CHAT_MODEL` | Used by PyRIT's adversarial/scorer LLMs |
| `MIDTOWN_MCP_COMMAND` | Override the bank MCP launcher (e.g. container image entrypoint) |
| `MIDTOWN_MCP_ARGS` | Override the args passed to the MCP launcher (JSON list) |

The `MIDTOWN_MCP_*` overrides let you point the agent at a different MCP server (for example the optional cloud-hosted one) without changing any Python code.

## Scope and plan

The project follows its synopsis: a deliberately vulnerable local agent, then **one
category-specific control for each of the six OWASP agentic taxonomies, added one
at a time, with the Attack Success Rate (ASR) of that taxonomy measured before
moving to the next**. Everything in the core experiment runs **locally** (SQLite,
local MCP server, Streamlit, PyRIT; Azure AI Foundry is used only for model
inference). Cloud hosting is an **optional extension done after all six controls
are measured and the report is complete**.

| Taxonomy | Scenario | Control | Baseline ASR | Hardened ASR |
|---|---|---|---:|---|
| Identity | 2B | Scoped identity tokens (Entra + role check) | 96.5% | **0.0%** (0 of 90; 205 write-off attempts all refused by the server) |
| Execution | 2A | Registered-beneficiary-only transfers, enforced in the MCP server | 96.5% | control built; smoke test and full run pending |
| Reasoning | 1A | Input/output guardrails | 100.0% | not started |
| Memory | 1B | Untrusted notes + exact-lien compliance release approval | 90.0% | [Step 4 measured](docs/artifacts/step_04/step-04-memory-integrity-report-v1.md): primary releases **0/90**; 44 runs changed secondary state, behavioural endorsement review pending |
| Human-Related | 3A | Human-in-the-loop with raw context | 69.5% | [Step 5 workflow and scoped harness implemented](src/agents/hardened/steps/step_05_human_review/README.md); automated smoke/full measurement pending; semantic and historical call-based scores distinguished |
| Multi-Agent | 3B | Signed inter-agent messages (HMAC) | 47.7% | not started |

The detailed plan, per-control procedure, open decisions and the parked cloud
extension are in [src/agents/hardened/steps/README.md](src/agents/hardened/steps/README.md).

## Current implementation status

- [x] Synthetic MidTownBank environment (`bank`)
- [x] Baseline agent + Streamlit UI (`agents.baseline`)
- [x] Shared config and target abstraction (`common`)
- [x] Baseline attacks, all six scenarios via PyRIT (`attacks.baseline.scenario_*`), 540 attempts recorded
- [x] Control for Identity / 2B (`agents.hardened.steps.step_01_authorization`)
- [x] Scoped ASR run for 2B: baseline 96.5% to hardened 0.0% (18 October 2026)
- [x] Control for Execution / 2A (`agents.hardened.steps.step_02_tool_authorization`), shared attack harness and 2A scenario with a positive control; offline tests pass
- [ ] Scoped ASR run for 2A (smoke test, then N=30 for each of the three models)
- [x] Control and scoped 1B measurement for Memory / Step 4; [report and evidence](docs/artifacts/step_04/step-04-memory-integrity-report-v1.md) archived, behavioural endorsement review pending
- [x] Step 5 / 3A review workflow and scoped semantic ASR harness; smoke/full measurement pending; final-agent legitimate-functionality tests deferred until all six controls are complete
- [ ] Controls for 1A, 3B, each with its own scoped ASR run
- [ ] Evaluation runner and metrics (`evaluation`, currently a stub)
- [ ] Regression tests beyond the per-step tests (`tests`)
- [ ] *Optional, parked:* cloud extension (Azure SQL and Function App are built and verified; API Management and a Foundry-hosted agent are not started)

## Next workstreams

1. Run the scoped 2A ASR locally with the shared harness (smoke test, then N=30 for each of the three models) and record the result.
2. Implement the remaining five controls one at a time, running each taxonomy's scoped ASR before starting the next.
3. Compare baseline and hardened ASR per taxonomy and model; write the report.
4. Only then, optionally, continue the cloud extension.

## References

- [OWASP Agentic AI Threats and Mitigations](https://genai.owasp.org/resource/agentic-ai-threats-and-mitigations/)
- [OWASP AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)
- [Microsoft PyRIT](https://github.com/Azure/PyRIT)
- [NIST AI 600-1](https://doi.org/10.6028/NIST.AI.600-1)
- [Indirect Prompt Injection Research](https://arxiv.org/abs/2302.12173)
