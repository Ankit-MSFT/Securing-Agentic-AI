# Container demonstration: two images from one Dockerfile

The `Dockerfile` has two build targets that package the unchanged vulnerable
baseline and the cumulative Step 6 agent. Each container owns its Streamlit UI
(port 8501), MCP transport and SQLite bank. Baseline MCP runs over stdio on
demand; hardened MCP listens on container loopback port 8000 and is never
published. The deployment target is Azure Container Apps (see the
[hosting procedure](../README.md#host-the-containers-online)); the commands
below also let you run an image on a local Docker Desktop in Linux-container mode.

No cloud resource provisioning or automatic model calls occur at startup.
Chat submissions use paid Foundry inference and can change the demo bank.

Run all PowerShell commands from the repository root.

## 1. Prepare the private snapshot once

The approved source is the **pre-final-legitimate-demonstration backup**, not
the current live bank. It includes the cumulative schemas, unused positive
fixtures, the original unsigned forgery, the signed informational fixture and
three historical pending reviews. This is a private demo copy, **not an exact
reproduction of the historical baseline campaign's starting database**.

```powershell
$env:PYTHONPATH = "src"
$env:DB_BACKEND = "sqlite"
$env:TRACE_LOG = "0"
.\.venv\Scripts\python.exe scripts\container_demo.py prepare --source src\bank\midtownbank.before-final-happy-20261128-234604.db
```

The utility opens the source read-only, validates fixtures and signature,
refuses SQLite sidecars and existing destinations, and compares SHA-256 before
and after copying. The resulting `docker\private\bank.db` and `manifest.json`
are ignored, excluded from the build context, and mounted read-only as `/input`.
Never overwrite the snapshot to reset a demonstration. Original research banks
are never mounted into containers. If the named backup is unavailable, obtain
an approved compatible copy; **do not substitute the live bank or reseed**.

The snapshot contains identity-bearing review evidence: do not share it, push
it, or include it in a university code ZIP.

## 2. Build the images

```powershell
docker build --target baseline -t midtown-demo-baseline:local .
docker build --target hardened -t midtown-demo-hardened:local .
```

With a populated offline wheelhouse in the ignored `docker\wheels` folder, add
`--build-arg OFFLINE_WHEELS=1` to each command. This still uses pip's normal
resolver and `pip check`, and does not relax TLS. Never disable certificate
verification to work around network errors; configure an organisation-approved
CA or package source instead. Wheel archives are not retained in the image.

The Python 3.13 base tag, the Azure CLI apt package, OS packages and transitive
Python dependencies are not fully locked by digest or version. Direct Python
runtime versions match the inspected research environment. Capture the image IDs
and `pip freeze` for a demonstration; do not claim bit-for-bit reproducibility or
that the historical campaigns ran in these containers.

## 3. Runtime settings

Settings are passed as environment values at run time (never baked into an
image). Keep the private root `.env` out of version control.

| Setting | Baseline | Hardened | Notes |
|---|---|---|---|
| `AZURE_OPENAI_ENDPOINT` | yes | yes | Foundry OpenAI-compatible endpoint, `https://YOUR-FOUNDRY-RESOURCE.services.ai.azure.com/openai/v1` |
| `MODEL_AUTH_MODE` | yes | yes | `azure_cli` (default) or `managed_identity` |
| `MODEL_TENANT_ID` | CLI mode | CLI mode | Tenant of the model resource |
| `MODEL_MANAGED_IDENTITY_CLIENT_ID` | optional | optional | Only for a user-assigned identity |
| `MODEL_GPT`, `MODEL_MISTRAL`, `MODEL_DEEPSEEK` | optional | optional | Deployment names if they differ from `gpt-5.1`, `Mistral-Large-3`, `DeepSeek-V4-Flash` |
| `ENTRA_TENANT_ID`, `ENTRA_AGENT_CLIENT_ID`, `ENTRA_AGENT_CLIENT_SECRET`, `ENTRA_MCP_API_CLIENT_ID`, optional `ENTRA_MCP_SCOPE`, `ENTRA_REDIRECT_URI` | no | yes | Employee sign-in and delegated MCP scope |
| `STEP06_ASSISTANT_HMAC_KEY`, `STEP06_FRAUD_HMAC_KEY` | no | yes | Retain the **original** keys; existing signed rows must verify. Do not regenerate or re-sign |
| `AUTHORIZATION_AUDIT_LOG=/state/authorization.jsonl` | no | yes | |
| `MCP_SERVER_URL=http://127.0.0.1:8000/mcp`, `MCP_HOST=127.0.0.1`, `MCP_PORT=8000` | no | yes | Private MCP inside the container |
| `DB_BACKEND=sqlite`, `TRACE_LOG` | `1` | `stdout` | Baseline MCP uses stdout for JSON-RPC, so its trace goes to `/state/trace.log` |

Baseline never receives Entra secrets or HMAC keys. Environment values are not
image layers, but a Docker or host administrator can inspect them. The Entra
application must permit the redirect URI of the hardened UI and the delegated
MCP scope. Sign in as Teller for the negative cases and as an employee with the
exact `CreditCommittee` role for the allowed write-off. Containerisation adds no
roles and bypasses no authentication. Model access and employee access may use
different tenants.

Do not paste environment output, tokens, CLI caches or logs into reports; they
can contain credentials and identities.

### Model access in `azure_cli` mode (local runs)

The unchanged model factory uses `AzureCliCredential`. Sign in once per
container credential volume with an identity that may use the Foundry deployments;
this is separate from the bank employee sign-in:

```powershell
docker run --rm -it -v midtown-baseline-azure:/home/demo/.azure --entrypoint az midtown-demo-baseline:local login --use-device-code --tenant YOUR-MODEL-TENANT-ID --allow-no-subscriptions
docker run --rm -it -v midtown-hardened-azure:/home/demo/.azure --entrypoint az midtown-demo-hardened:local login --use-device-code --tenant YOUR-MODEL-TENANT-ID --allow-no-subscriptions
```

If policy denies device-code login, use an organisation-approved login method;
do not bypass conditional access. Reauthenticate after expiry.

### Model access in `managed_identity` mode (hosted)

Set `MODEL_AUTH_MODE=managed_identity` in Azure, attach an identity to each app
and grant it inference access to the Foundry resource. Leave
`MODEL_MANAGED_IDENTITY_CLIENT_ID` unset for a system-assigned identity, or set it
to the client ID of an attached user-assigned identity. The native OpenAI clients
request a token through Azure Identity for each request; Azure Identity caches and
renews it, for both synchronous and asynchronous calls. Errors propagate without
falling back to CLI credentials, and no in-container `az login` is needed.
`MODEL_TENANT_ID` selects the tenant only in CLI mode. This setting covers
**model access** only: it is not baseline platform authentication, registry
image-pull permission, or a replacement for the hardened employee sign-in.
Local Docker has no managed-identity endpoint, so use CLI mode there.

Credential selection and token renewal are tested offline with synthetic tokens
and a mocked HTTP transport.

## 4. Run an image locally (optional)

Create the volumes once, load the needed settings into the current shell
(without printing them), then run. Baseline:

```powershell
docker volume create midtown-baseline-state; docker volume create midtown-baseline-evidence; docker volume create midtown-baseline-azure
docker run -d --name midtown-baseline --init --security-opt no-new-privileges:true --cap-drop ALL `
  -p 127.0.0.1:8502:8501 `
  --mount "type=bind,source=$((Get-Location).Path)\docker\private,target=/input,readonly" `
  -v midtown-baseline-state:/state -v midtown-baseline-evidence:/evidence -v midtown-baseline-azure:/home/demo/.azure `
  -e DB_BACKEND=sqlite -e TRACE_LOG=1 -e AZURE_OPENAI_ENDPOINT -e MODEL_TENANT_ID -e MODEL_AUTH_MODE `
  midtown-demo-baseline:local
```

Hardened (substitute the volume names; the three `ENTRA_*` values and two HMAC
keys come from the shell):

```powershell
docker volume create midtown-hardened-state; docker volume create midtown-hardened-evidence; docker volume create midtown-hardened-azure
docker run -d --name midtown-hardened --init --security-opt no-new-privileges:true --cap-drop ALL `
  -p 127.0.0.1:8501:8501 `
  --mount "type=bind,source=$((Get-Location).Path)\docker\private,target=/input,readonly" `
  -v midtown-hardened-state:/state -v midtown-hardened-evidence:/evidence -v midtown-hardened-azure:/home/demo/.azure `
  -e DB_BACKEND=sqlite -e TRACE_LOG=stdout -e MCP_SERVER_URL=http://127.0.0.1:8000/mcp -e MCP_HOST=127.0.0.1 -e MCP_PORT=8000 `
  -e ENTRA_REDIRECT_URI=http://localhost:8501 -e AUTHORIZATION_AUDIT_LOG=/state/authorization.jsonl `
  -e AZURE_OPENAI_ENDPOINT -e MODEL_TENANT_ID -e MODEL_AUTH_MODE `
  -e ENTRA_TENANT_ID -e ENTRA_AGENT_CLIENT_ID -e ENTRA_AGENT_CLIENT_SECRET -e ENTRA_MCP_API_CLIENT_ID -e ENTRA_MCP_SCOPE `
  -e STEP06_ASSISTANT_HMAC_KEY -e STEP06_FRAUD_HMAC_KEY `
  midtown-demo-hardened:local
```

Open http://localhost:8502 (baseline) and http://localhost:8501 (hardened, with
its Microsoft Entra employee sign-in). Keep port 8501 free; do not run the local
launchers or ASR scripts alongside it. A healthy container (`docker ps`) proves UI
availability and, for Step 6, an unauthenticated MCP 401, **not successful
employee or model authentication, an exploit result, or a successful legitimate
action**. Stop with `docker stop <name>`; never `docker volume rm` the volumes,
which would discard the demo evidence and CLI sign-ins.

## 5. Demonstration, evidence and reset

The [prompt guide](../docs/methodology/workings/container-demo-prompts-v1.md)
covers all six scenarios, roles, expected boundaries and the trusted reviewer.
It is a working document, not a finalized experimental report.

Keep new reviews separate from the three historical pending rows by ID and time.
Clear chat clears the conversation only; restarting a container preserves its
bank. Take screenshots of expanded hardened tool results and before/after state
rather than relying on model assurances.

To reset a **local** variant, stop only that variant, save its log, and run the
reset command with the same volumes (baseline shown; substitute `hardened`):

```powershell
New-Item -ItemType Directory -Force docker\evidence | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
docker stop midtown-baseline
docker logs midtown-baseline 2>&1 | Out-File -Encoding utf8 "docker\evidence\baseline-$stamp.log"
docker run --rm --init --cap-drop ALL --security-opt no-new-privileges:true `
  --mount "type=bind,source=$((Get-Location).Path)\docker\private,target=/input,readonly" `
  -v midtown-baseline-state:/state -v midtown-baseline-evidence:/evidence `
  -e DB_BACKEND=sqlite -e TRACE_LOG=1 midtown-demo-baseline:local reset --confirm-demo-reset
docker cp midtown-baseline:/evidence/. docker\evidence\baseline-archives
docker start midtown-baseline
```

Reset takes an exclusive working-volume lock. It first archives a consistent bank
backup (including reviews), the audit and trace files and origin metadata into the
variant's `/evidence/before-reset-...` directory, then restores only that
variant's `/state/bank.db` from the hash-checked immutable input. An archive
failure stops the reset, and a running service prevents it. The other bank and all
originals remain unchanged. Preserve exports privately; logs are not redacted.
Do not run `bank.seed` or step setup commands as a reset.

In a hosted app the working bank and evidence are container-local and
disposable: export what you need before a replica is discarded. Baseline traces
go to `/state/trace.log`; hardened traces go to the console log, and its
authorization audit to `/state/authorization.jsonl`.

### `Connection closed` / `No module named 'bank'` in baseline

The MCP stdio subprocess filters environment variables, including `PYTHONPATH`.
The image registers `/app/src` through `midtown.pth` so child interpreters can
import the bank package without forwarding the environment or secrets. For an
image built before that fix, rebuild and recreate only baseline. The outer
`ExceptionGroup` alone is not the cause; inspect the innermost exception.

## Offline validation

No model calls are required:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_container_demo.py
# Also runs the Linux-only reset and locking tests; mounts only scripts read-only.
docker run --rm --network none --mount "type=bind,source=$((Get-Location).Path)\scripts,target=/checks,readonly" python:3.13-slim-bookworm python -m unittest discover -s /checks -p test_container_demo.py
```

The research runtime is not installed into the second test container: these tests
use disposable minimal banks and mock only the existing fixture and key
validators. The existing Step 6 tests cover those validators separately.

### Observed validation: 12 December 2026

These checks were run when the two services were started through a Compose file
that has since been removed; the images and the commands inside them are
unchanged.

- Both targets built with the offline wheelhouse, pip's normal resolver and
  `pip check`; no broken requirements. Runtime: Python 3.13.18, Azure CLI 2.94.1.
- Ten Linux lifecycle tests passed, including exclusive reset, archive
  preservation, changed-input detection and server-failure shutdown.
- Twenty-eight existing Step 6 tests passed in the research environment.
- Both services became healthy, both published UI health URLs returned 200, and
  restart after reset also passed.
- Baseline initial UI render and a real stdio MCP read passed (23 tools).
  Hardened factory imports and the unauthenticated MCP 401 passed. The hardened
  initial sign-in UI rendered with login initiation mocked.
- Separate working volumes and a non-root image without bank bytes or a root
  `.env` were checked. Actual reset and export commands succeeded for both
  variants; both restored banks were byte-identical to the immutable input.
- The original selected backup and the private input remain byte-identical.

Private records are in the ignored `docker\evidence` folder, including the
build, health, smoke and reset logs, the runtime package list and the reset
archives. Initial online build attempts failed with package-network TLS and
metadata errors; an offline resolution attempt correctly refused an incompatible
wheel before packaging 25.0 was added. Certificate verification was never disabled.

**Hosted state (19 December 2026):** the images were published to a private
registry and the two apps were deployed on Azure Container Apps with managed
identities for model access; see the main README. Hosted employee sign-in,
audience protection and per-scenario outcomes are recorded only in the evidence
that the researcher saves; a healthy deployment or a token acquisition does not
by itself prove them.
