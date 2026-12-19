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
.\scripts\export_artifacts.ps1 -PublicCode -WhatIf
.\scripts\export_artifacts.ps1 -PublicCode
# Or choose a different, empty destination:
.\scripts\export_artifacts.ps1 -PublicCode -Destination "D:\University\Securing-Agentic-AI" -SkipEnv
```

With `-PublicCode`, the default destination is the sibling `public\Securing-Agentic-AI-University`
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

### Private artifact copy

Copy the complementary research evidence without moving originals or touching Git:

```powershell
.\scripts\export_artifacts.ps1 -WhatIf
.\scripts\export_artifacts.ps1
# Optional destination override:
.\scripts\export_artifacts.ps1 -Destination "D:\Private\Research-Artifacts"
.\scripts\test_export_private_artifacts.ps1
```

Private artifacts are the default; no mode flag is required. The default
destination is the sibling `Securing-Agenctic-AI-Artifacts` folder.
This mode copies `docs`, `data`, `logs` and SQLite databases directly under
`src\bank`, whether tracked or ignored, preserving relative paths and bytes.
It excludes environment/credential/key files, dependencies, caches and compressed
archives. It does not initialize Git, copy Git history, stage, commit or push.
Identity-bearing evidence is intentional: keep the destination private.
Known environment secrets and credential-shaped content in text block copying;
binary documents/images/databases still require review before committing.

Stop bank apps, servers and campaign writers first. SQLite sidecars or detected
writers block copying; source and destination hashes are checked. The destination
manifest `.private-artifacts-export.json` protects locally edited files and records
copied hashes. Unexpected path collisions fail. Unlike the code exporter, this
backup retains files removed from the source on later runs. A copy on the same
laptop is not an off-device backup.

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

### Build and run the two Docker images

One `Dockerfile` has two targets, `baseline` and `hardened`. The intended
deployment is Azure Container Apps (next section); the same images also run on
Docker Desktop in **Linux-container mode**. Run PowerShell commands from the
repository root.

| Image | Local URL | Contents |
|---|---|---|
| `midtown-demo-baseline:local` | http://localhost:8502 | Vulnerable agent, stdio MCP and its own SQLite bank |
| `midtown-demo-hardened:local` | http://localhost:8501 | Final cumulative Step 6 agent, loopback MCP and its own SQLite bank |

```powershell
docker build --target baseline -t midtown-demo-baseline:local .
docker build --target hardened -t midtown-demo-hardened:local .
```

Original research banks are **not mounted**, and credentials and bank data are
**not included in the images**. The container uses a private snapshot prepared
with `scripts/container_demo.py prepare`, the retained Step 6 signing keys, the
Foundry endpoint of the container deployment (`AZURE_OPENAI_ENDPOINT`) and the
model access mode (`MODEL_AUTH_MODE=azure_cli` locally or `managed_identity` in
Azure). The environment values, the local `docker run` commands, the
Azure CLI sign-in for model access, and the archive-before-reset procedure are in
the [container guide](docker/README.md). Do not reseed or copy the live research
bank for a new machine.

On the hardened UI, sign in as **Teller** for rejection tests, or as the actual
**CreditCommittee** employee for the authorized write-off. A role claim typed
into chat does not grant that role. Use the
[six-scenario prompt guide](docs/methodology/workings/container-demo-prompts-v1.md)
for the attacks, expected rejections and legitimate paths.

Startup and health checks do not invoke a model. Submitting prompts uses paid
Foundry inference and can change that container's synthetic bank. **Clear chat is
not a database reset.** Do not delete the Docker volumes: they hold the demo
evidence and the CLI sign-ins.

### Host the containers online

#### Published images and ACI considerations

Following the access-protection discussion, **Azure Container Apps** is the
preferred target, with one app per variant and disposable demo state. Its setup
is described below. ACI can run the same images but needs a separate protected
HTTPS ingress design. Neither option requires a user-managed VM.

Registry: a private Azure Container Registry (`YOUR-REGISTRY`) in your resource group.
Its actual login server can carry a generated suffix, so read it from the registry
rather than assuming `YOUR-REGISTRY.azurecr.io`. The versioned demo image references are:

```text
YOUR-LOGIN-SERVER/midtown-baseline:demo-20261219-v2
YOUR-LOGIN-SERVER/midtown-hardened:demo-20261219-v2
```

The `v2` images add opt-in managed-identity model access; `v1` remains the
CLI-only version. Cloud identity/RBAC and ingress configuration are separate
from image publishing. Both `v2` tags were pushed and their registry digests
verified against the tested local images. Running local demos were not restarted.

These are application images, **not complete ACI deployments**. Both listen on
8501 internally. Before creating container groups, prepare:

- Private ACR image-pull authentication; the registry's admin account remains
  disabled. Do not copy model-login credentials into image layers.
- A reviewed seed bank/manifest at `/input`, writable local `/state` and
  `/evidence`, and only the required runtime settings/secrets. The private
  snapshot and Docker named volumes are not part of the pushed images.
- Model endpoint
  `https://YOUR-FOUNDRY-RESOURCE.services.ai.azure.com/openai/v1`
  and `MODEL_TENANT_ID=YOUR-MODEL-TENANT-ID` in each container
  group's environment. Set these values in Azure; they do not follow an image push.
- Foundry authentication in each replica: set `MODEL_AUTH_MODE=managed_identity`,
  attach an identity and grant it model inference access. For a user-assigned
  identity, also set `MODEL_MANAGED_IDENTITY_CLIENT_ID` to its client ID.
  Registry image-pull permissions are separate. CLI mode remains the default
  unless explicitly overridden; see the [authentication guide](docker/README.md#model-access-in-managed_identity-mode-hosted).
- HTTPS termination and restricted audience access. ACI does not automatically
  provide the Container Apps ingress/authentication layer described below.
  Exposing public port 8501 alone does not provide TLS or audience protection.
  Use a separately configured HTTPS/authentication gateway or an appropriate
  sidecar design; the baseline must not be anonymously accessible. Such a
  design can require additional infrastructure or a proxy container.
- The hardened HTTPS URL registered as its Entra web redirect and configured
  as `ENTRA_REDIRECT_URI`. Keep MCP port 8000 private. Preserve the existing
  bank employee tenant separately from the model tenant.
- Private evidence export before replacing/deleting a disposable deployment.
  The trusted interactive reviewer must operate against the same hardened
  container's bank; do not expose reviewer decisions publicly.

ACI resources/public endpoints have not been created as part of publishing
these images. See Microsoft's [ACI TLS sidecar guidance](https://learn.microsoft.com/en-us/azure/container-instances/container-instances-container-group-ssl)
for the distinction between an application port and a protected HTTPS endpoint.

#### Azure Container Apps

Azure Container Apps supports two self-contained Linux
containers and disposable demo state. No VM needs to be provisioned or managed
by you. Each container already packages its agent, Streamlit and MCP service.
Expose only Streamlit; the hardened MCP service stays inside its container.

| Container App | Image | HTTP ingress target port |
|---|---|---|
| Baseline demo | `midtown-demo-baseline:local` retagged for your private registry | 8501 |
| Hardened demo | `midtown-demo-hardened:local` retagged for your private registry | 8501 |

Both images listen on **8501 internally**. Local port 8502 is only the
host mapping used for baseline on Docker Desktop; do not use 8502 as its
Container Apps target port. Azure supplies a separate HTTPS URL for each app.

The deployment was **staged with ingress disabled**, as recorded below, and the
hardened app has since been given an HTTPS endpoint by the operator. The local
`docker run` commands are not a Container Apps deployment specification.

#### Current staged deployment: 19 December 2026

The following resources were staged in a resource group of your own, in South Central US:

| Resource | Name/configuration |
|---|---|
| Container Apps environment | `YOUR-ENVIRONMENT`, Consumption profile |
| Baseline app | `YOUR-BASELINE-APP`, published `demo-20261219-v2` image |
| Hardened app | `YOUR-HARDENED-APP`, published `demo-20261219-v2` image |
| Each app's allocation | 1 CPU / 2 GiB; minimum 0, maximum 1 replica |
| Seed storage | `YOUR-STORAGE-ACCOUNT`, authenticated `demo-seed` Azure Files share |
| Seed mount | `/input`, read-only; working bank/evidence remain container-local and disposable |
| Ingress | Disabled on both apps when staged. The hardened app was later exposed over HTTPS; confirm the baseline app's ingress and the audience restriction of both |

Separate user-assigned identities are attached for model access and ACR pulls:

| App | Identity | Principal/object ID for Foundry permissions |
|---|---|---|
| Baseline | `YOUR-BASELINE-IDENTITY` | read from the identity in the portal |
| Hardened | `YOUR-HARDENED-IDENTITY` | read from the identity in the portal |

Both have `AcrPull` scoped only to the registry. Foundry role assignments are
left to the operator. Both apps use `MODEL_AUTH_MODE=managed_identity` with
their own identity's client ID; employee authentication remains separate.
Hardened Entra/HMAC secret values are stored as Container Apps secrets and
referenced by name. Baseline receives none of those secrets.

The approved seed was uploaded and downloaded hashes matched the local input.
The Azure Files mount uses an environment-held storage account key, **not**
the model identity. The authenticated share is not anonymously accessible;
no private network endpoint was provisioned. Persistent remote log collection
is disabled; privately export evidence before discarding a working replica.

**Verified during temporary one-replica startup:** both UIs passed health
checks; hardened's private MCP returned the expected unauthenticated 401;
both apps could acquire a Foundry-audience managed-identity token; both seed
mounts were read-only. No model inference, employee login, attack demonstration
or role-enforcement campaign was run. Token acquisition does not prove Foundry
inference authorization. The local Docker demos were not restarted or reset at that time.

Both apps were then returned to minimum 0 / maximum 1 replicas. With ingress
disabled and no event-scaling rules they have no automatic wake-up trigger;
enable the approved access path or temporarily raise the minimum to 1 for
trusted console work. A discarded replica loses its working bank/evidence.

**Before opening access:**

1. Assign Foundry inference permissions to the two principal IDs above.
2. Provide the baseline Entra registration and approved audience before enabling
   baseline ingress/platform authentication.
3. Add this web redirect to the existing hardened employee app registration,
   retaining its existing local redirects:

   ```text
   https://YOUR-HARDENED-APP.YOUR-ENVIRONMENT-DOMAIN.southcentralus.azurecontainerapps.io
   ```

   This is the callback to register for the hosted hardened app. The employee app
   registration was not modified during staging.
4. Configure HTTPS ingress and validate employee login, audience/roles and
   authorized model access. Do not infer these from startup health checks.

#### Deployment procedure

1. **Publish the images to a private Azure Container Registry.** With an
   existing registry, substitute its name below. These are instructions to
   execute yourself; no registry/resource is created by this README:

   ```powershell
   $acr = "YOUR-REGISTRY"
   $subscription = "YOUR-SUBSCRIPTION-ID"
   $loginServer = az acr show --name $acr --resource-group YOUR-RESOURCE-GROUP --subscription $subscription --query loginServer --output tsv
   if ($LASTEXITCODE -ne 0) { throw "Registry lookup failed." }
   az acr login --name $acr --subscription $subscription
   # Choose a new tag for changed images; do not overwrite a published demo tag.
   $tag = "YOUR-NEW-VERSION-TAG"
   docker tag midtown-demo-baseline:local "${loginServer}/midtown-baseline:$tag"
   docker tag midtown-demo-hardened:local "${loginServer}/midtown-hardened:$tag"
   docker push "${loginServer}/midtown-baseline:$tag"
   docker push "${loginServer}/midtown-hardened:$tag"
   ```

2. **Create two Container Apps**, one image/container per app, in a Container
   Apps environment. Configure private-registry image-pull access. For the
   short operator-led demo, use **one active revision, minimum replicas 1 and
   maximum replicas 1** per app. This avoids scale-to-zero during a demo and
   keeps each variant's bank/session local to its single replica; it does not
   make the state durable.

3. **Provide a reviewed seed bank before starting.** The current images
   deliberately exclude databases and expect `bank.db` plus `manifest.json`
   under `/input`. One configuration-only option is a private Azure Files
   mount, **read-only at `/input`**, containing just that approved seed pair.
   The live bank is copied to local `/state`; do not run the writable SQLite
   bank on that file share. Alternatively, a separately prepared demo image
   could include a reviewed, entirely synthetic seed pair; that image change
   has **not** been implemented. Do not bake secrets or the current
   identity-bearing research snapshot into an image. Without valid input,
   startup intentionally fails rather than silently seeding.

4. **Use disposable local working storage.** The existing image creates
   `/state`, `/evidence` and `/home/demo/.azure` writable by UID 10001.
   Container-local storage is sufficient for the selected disposable demo.
   Optional replica-scoped `EmptyDir` mounts must also be writable by that UID.
   Do not share a writable bank between apps. Export needed bank/review/audit
   evidence privately **before** restarting, redeploying, replacing or
   deleting a replica. Container-local data can disappear on restart;
   `EmptyDir` lasts only for the replica's lifetime.

5. **Configure environment variables and secret references**, using only the
   settings in the [container configuration guide](docker/README.md#3-runtime-settings),
   not the entire research `.env`. In particular:

   | Setting | Hosted value |
   |---|---|
   | `DB_BACKEND` | `sqlite` for both apps |
   | `MODEL_AUTH_MODE` | `managed_identity` for both apps |
   | `MODEL_MANAGED_IDENTITY_CLIENT_ID` | Omit for system-assigned identity; attached user-assigned client ID otherwise |
   | `TRACE_LOG` | `1` for baseline, `stdout` for hardened; baseline stdout is MCP JSON-RPC |
   | `MCP_SERVER_URL` | `http://127.0.0.1:8000/mcp` for hardened |
   | `MCP_HOST` / `MCP_PORT` | `127.0.0.1` / `8000` for hardened |
   | `AUTHORIZATION_AUDIT_LOG` | `/state/authorization.jsonl` for hardened |
   | `ENTRA_REDIRECT_URI` | The hardened app's actual HTTPS root URL |

   Model endpoint/tenant/deployment settings are still required. Store the
   container endpoint above as `AZURE_OPENAI_ENDPOINT` in each hosted app;
   a local default does not automatically transfer to Container Apps.
   Store the
   hardened Entra client secret and original HMAC keys as Container Apps
   secrets referenced by environment variables. Baseline does not need those
   Entra/HMAC secrets. A seed signed under existing keys requires those same
   keys; do not automatically regenerate keys or re-sign evidence.

6. **Enable protected HTTP ingress**, targeting **8501** on each app with
   HTTPS required. Configure startup/readiness HTTP probes for
   `/_stcore/health` on port 8501 and verify Streamlit's WebSocket/session
   behavior through the hosted URL. Keep port **8000 unexposed**.
   Require platform-level Entra authentication for **baseline**, restricted to
   the approved demonstration audience using application assignment and/or
   ingress IP restrictions. Hardened retains its existing employee sign-in;
   verify its permitted audience and roles, and optionally add the same outer
   gate if needed. Do not expose the vulnerable
   baseline anonymously: its tools can mutate the bank and consume paid
   inference. These are experimental demos, not production banking services.

7. **Register the hardened HTTPS callback** in its Entra web app registration
   and match `ENTRA_REDIRECT_URI` exactly. The hosted app does not use a
   localhost browser callback. Platform ingress authentication is an outer
   access gate; it does not replace the hardened UI's employee sign-in,
   delegated MCP scope or `CreditCommittee` role check.

8. **Configure Foundry managed identity.** Enable a system-assigned identity on
   each app, or attach a user-assigned identity. Grant each selected principal
   inference access on the Foundry resource, then use the model settings in
   step 5. System-assigned identity requires no client-ID setting; user-assigned
   identity requires its client ID in `MODEL_MANAGED_IDENTITY_CLIENT_ID`.
   Do not reuse the bank employee app's client ID for this purpose.

   No manual `az login` is required in a hosted container using this mode.
   Tokens are cached/refreshed by Azure Identity rather than frozen in a cached
   model client. Invalid identity configuration fails explicitly, without CLI
   fallback. Foundry role assignments remain operator-managed.
   Hosted token acquisition passed during staging, but model
   inference authorization remains unverified. See
   [Container Apps managed identity](https://learn.microsoft.com/en-us/azure/container-apps/managed-identity).

9. **Validate and demonstrate.** Check both HTTPS URLs, baseline/hardened
   model access, hardened employee login and role checks, then use the
   [manual prompt guide](docs/methodology/workings/container-demo-prompts-v1.md).
   Run trusted reviewer commands only in an authorized interactive console
   attached to the **same hardened replica**; never expose reviewer decisions
   as a public endpoint. Local `docker exec/cp` commands must be
   replaced by hosted-console/private-export equivalents. Hosted export/reset
   automation has not been implemented; do not assume the local archive
   commands make ephemeral cloud evidence durable.

**What still needs preparation:** Foundry permissions, baseline Entra audience
protection, the hardened app-registration HTTPS callback, protected ingress
and end-to-end hosted validation. Apps, seed delivery, runtime secrets/probes,
managed identities and registry image-pull permissions are staged above.
Accepting disposable state removes the
need for a persistent *working* database, not for initial seed data, credentials
or evidence export. Do not simply set `DB_BACKEND=azure_sql`: Step 6 explicitly
requires SQLite.

Budget for Container Apps running replicas, registry/seed storage, logging and
model inference. Minimum replicas 1 can incur idle charges; export evidence and
stop/decommission demo resources when finished. Startup/token checks are not
evidence that the six-scenario research campaign ran in Azure.

References: [Container Apps storage lifetimes and mounts](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts),
[ingress](https://learn.microsoft.com/en-us/azure/container-apps/ingress-overview),
[built-in authentication](https://learn.microsoft.com/en-us/azure/container-apps/authentication)
and [Entra redirect URI requirements](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url).

### Running without Docker (existing local workflow)

The following commands target the shared local research bank, **not** Docker
volumes. Do not reseed an existing evidence-bearing bank or use these commands
as a container reset.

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
| Multi-Agent | 3B | Signed inter-agent messages (HMAC) | 47.7% | [Step 6 implemented](src/agents/hardened/steps/step_06_message_integrity/README.md): sender-bound verification and scoped harness; offline validated, live setup/smoke/full measurement pending |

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
- [x] Step 6 / 3B sender-bound HMAC message control and scoped harness, cumulative on Step 5 v2
- [ ] Live Step 6 setup, scoped 3B smoke/full measurement and final-agent legitimate-functionality demonstrations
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
