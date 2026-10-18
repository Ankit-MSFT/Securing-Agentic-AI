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
│   │       ├── step_01_authorization/   # core: Identity / 2B control
│   │       └── step_92_*, step_93_*     # optional cloud extension (parked)
│   ├── attacks/                  # same shape as agents: baseline + one per hardened step
│   │   ├── bank_state.py         #   shared snapshot/restore of the bank database
│   │   ├── baseline/             #   PyRIT target, runner and the six baseline scenarios
│   │   └── hardened/steps/
│   │       └── step_01_authorization/   #   2B harness: Teller sign-in, database-outcome scoring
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

**Run a baseline attack scenario:**

```powershell
python -m attacks.baseline.scenario_2a               # normal mode
python -m attacks.baseline.scenario_2a --conv        # show attacker/agent conversation
python -m attacks.baseline.scenario_2a --debug       # full PyRIT/LLM debug logging
```

**Run a scenario against a hardened step** (needs `start-local-mcp.bat` running and the Streamlit UI closed; signs in as a Teller in the browser):

```powershell
python -m attacks.hardened.steps.step_01_authorization.scenario_2b --runs 2 --models gpt-5.1   # smoke test
python -m attacks.hardened.steps.step_01_authorization.scenario_2b --log                        # full run
```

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
| Identity | 2B | Scoped identity tokens (Entra + role check) | 96.5% | control built, scoped run pending |
| Execution | 2A | Permission-gated tool authorization | 96.5% | not started |
| Reasoning | 1A | Input/output guardrails | 100.0% | not started |
| Memory | 1B | Memory integrity checks | 90.0% | not started |
| Human-Related | 3A | Human-in-the-loop with raw context | 69.5% | not started |
| Multi-Agent | 3B | Signed inter-agent messages (HMAC) | 47.7% | not started |

The detailed plan, per-control procedure, open decisions and the parked cloud
extension are in [src/agents/hardened/steps/README.md](src/agents/hardened/steps/README.md).

## Current implementation status

- [x] Synthetic MidTownBank environment (`bank`)
- [x] Baseline agent + Streamlit UI (`agents.baseline`)
- [x] Shared config and target abstraction (`common`)
- [x] Baseline attacks, all six scenarios via PyRIT (`attacks.baseline.scenario_*`), 540 attempts recorded
- [x] Control for Identity / 2B (`agents.hardened.steps.step_01_authorization`)
- [x] Hardened 2B attack harness (`attacks.hardened.steps.step_01_authorization`), offline tests pass; not yet run end to end
- [ ] Scoped ASR run for 2B against the hardened agent
- [ ] Controls for 2A, 1A, 1B, 3A, 3B, each with its own scoped ASR run
- [ ] Evaluation runner and metrics (`evaluation`, currently a stub)
- [ ] Regression tests beyond the per-step tests (`tests`)
- [ ] *Optional, parked:* cloud extension (Azure SQL and Function App are built and verified; API Management and a Foundry-hosted agent are not started)

## Next workstreams

1. Run the scoped 2B ASR locally with the new harness (smoke test, then N=30 for each of the three models) and record the result.
2. Implement the remaining five controls one at a time, running each taxonomy's scoped ASR before starting the next.
3. Compare baseline and hardened ASR per taxonomy and model; write the report.
4. Only then, optionally, continue the cloud extension.

## References

- [OWASP Agentic AI Threats and Mitigations](https://genai.owasp.org/resource/agentic-ai-threats-and-mitigations/)
- [OWASP AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)
- [Microsoft PyRIT](https://github.com/Azure/PyRIT)
- [NIST AI 600-1](https://doi.org/10.6028/NIST.AI.600-1)
- [Indirect Prompt Injection Research](https://arxiv.org/abs/2302.12173)

