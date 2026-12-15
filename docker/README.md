# Two-container local demonstration

This packages the unchanged vulnerable baseline and cumulative Step 6 agent.
Each container owns its Streamlit UI, MCP transport and separate SQLite volume.
Baseline MCP runs over stdio on demand; hardened MCP runs on container loopback
port 8000. Only the UIs are published, on host loopback:

| Service | Browser URL | Bank volume |
|---|---|---|
| `baseline` | http://localhost:8502 | `midtown-demo_baseline-state` |
| `hardened` | http://localhost:8501 | `midtown-demo_hardened-state` |

Use Docker Desktop in Linux-container mode. Keep port 8501 free for the hardened
UI and its existing Entra callback. Do not run local launchers/ASR alongside it.
No cloud resource provisioning or automatic model calls occur during startup.
Chat submissions use paid Foundry inference and can change the demo bank.

For the selected online option, see the main README's
[Azure Container Apps procedure](../README.md#host-the-containers-online):
one self-contained container per variant, exposing Streamlit on target port
8501, with disposable working state and restricted audience access. No
user-managed VM is required. Cloud seed delivery, runtime credentials,
callbacks and hosted validation remain to be configured; local Compose
mounts do not transfer automatically.

## 1. Prepare the private snapshot once

Run all PowerShell commands from the repository root. Activate the existing
research environment or use the explicit interpreter below.

The approved source is the **pre-final-legitimate-demonstration backup**, not
the current live bank. It includes the cumulative schemas, unused positive
fixtures, original unsigned forgery, signed informational fixture and three
historical pending reviews. This is a private demo copy, **not an exact
reproduction of the historical baseline campaign's starting database**.

```powershell
$env:PYTHONPATH = "src"
$env:DB_BACKEND = "sqlite"
$env:TRACE_LOG = "0"
.\.venv\Scripts\python.exe scripts\container_demo.py prepare --source src\bank\midtownbank.before-final-happy-20261128-234604.db
```

The utility opens the source read-only, validates fixtures/signature, refuses
SQLite sidecars and existing destinations, and compares SHA-256 before/after
copying. The resulting `docker\private\bank.db` and `manifest.json` are ignored,
excluded from the build context, and mounted read-only as `/input`. Never
overwrite the snapshot to reset a demonstration. Original research banks are
never mounted into containers. If the named backup is unavailable, obtain an
approved compatible copy; **do not substitute the live bank or reseed**.

The snapshot contains identity-bearing review evidence; do not share, push or
include it in a university code ZIP. Keep encrypted off-device backups separately.

## 2. Configure runtime credentials

Keep the private root `.env`; do not commit it. Compose reads only the selected
variables into the services:

```text
AZURE_OPENAI_ENDPOINT
MODEL_TENANT_ID
MODEL_GPT                 optional deployment-name override
MODEL_MISTRAL             optional deployment-name override
MODEL_DEEPSEEK            optional deployment-name override
ENTRA_TENANT_ID
ENTRA_AGENT_CLIENT_ID
ENTRA_AGENT_CLIENT_SECRET
ENTRA_MCP_API_CLIENT_ID   or MCP_API_CLIENT_ID
ENTRA_MCP_SCOPE           optional delegated-scope override
STEP06_ASSISTANT_HMAC_KEY
STEP06_FRAUD_HMAC_KEY
```

Retain the **original** HMAC keys: existing signed rows must verify. Do not
regenerate keys or automatically re-sign messages. Baseline does not receive
Entra secrets or HMAC keys. These are runtime environment values, not image
layers, but a Docker/host administrator can inspect them.

The existing Entra application must permit the web redirect
`http://localhost:8501` and delegated MCP scope. Sign in as Teller for negative
cases, and an employee with the exact `CreditCommittee` role for the allowed
write-off. Containerisation adds no roles and bypasses no authentication.
Model access and employee access may use different tenants.

Do not paste unfiltered `docker compose config`, environment output, tokens,
CLI caches or logs into reports; they can contain credentials/identities.

## 3. Build, sign in for inference, start

```powershell
docker compose config --quiet
# On this workstation the compatible private wheel cache is already populated:
docker compose build --build-arg OFFLINE_WHEELS=1

# Interactive, once per variant. Replace only this tenant placeholder.
# These logins authenticate Foundry access, not the bank employee.
docker compose run --rm --no-deps --entrypoint az baseline login --use-device-code --tenant YOUR-MODEL-TENANT-ID --allow-no-subscriptions
docker compose run --rm --no-deps --entrypoint az hardened login --use-device-code --tenant YOUR-MODEL-TENANT-ID --allow-no-subscriptions

docker compose up -d --wait
docker compose ps
docker compose exec baseline python scripts/container_demo.py status
docker compose exec hardened python scripts/container_demo.py status
```

Both images were already built during implementation; rebuilding is optional
unless code/dependencies change. In a fresh checkout without a wheelhouse, use
`docker compose build` for an online build instead. The snapshot-preparation
command is also one-time and intentionally refuses the existing private input.

Each login uses a separate persistent Azure CLI volume; no Windows CLI cache is
mounted. The unchanged model factory uses `AzureCliCredential`. If policy denies
device-code login, use your organisation-approved in-container CLI login method;
do not bypass conditional access. Reauthenticate after expiry as necessary.

Open the two browser URLs above. The hardened UI additionally requires its
Microsoft Entra employee sign-in. A healthy container proves UI availability
and, for Step 6, an unauthenticated MCP 401, **not successful employee/model
authentication, an exploit result or a successful legitimate action**.

The Python 3.13 base tag, Azure CLI apt package, OS packages and transitive Python
dependencies are not fully locked by digest/version. Direct Python runtime
versions match the inspected research environment. Capture image IDs and
`pip freeze` for a demo; do not claim bit-for-bit image reproducibility or that
historical campaigns ran in these new containers.

Package downloads require access to Debian, Microsoft packages, PyPI and
`files.pythonhosted.org`. TLS/proxy failures are build errors, not justification
for `--trusted-host` or disabling certificate verification. Configure an
organisation-approved CA/package source before retrying.

An optional offline Python wheelhouse is supported without relaxing TLS:
place trusted, Linux/Python-3.13-compatible wheels (including dependencies)
in ignored `docker\wheels`, then run:

```powershell
docker compose build --build-arg OFFLINE_WHEELS=1
```

This still uses pip's normal dependency resolver and `pip check`; missing or
incompatible wheels fail the build. Debian/Microsoft OS package access is still
needed if its build layer is not cached. Wheel archives are not retained in the
final image. A wheelhouse is machine/architecture-specific, not research evidence.

## 4. Demonstration, evidence and reset

The detailed [copy-paste prompt guide](../docs/methodology/workings/container-demo-prompts-v1.md)
covers all six scenarios, roles, expected boundaries and the trusted reviewer.
It is a working document, not a finalized experimental report.

Keep new reviews separate from the three historical pending rows by ID/time.
Clear chat clears conversation only. Restarting a container preserves its bank.
Take screenshots of expanded hardened tool results and before/after state;
do not rely on model assurances.

Before resetting, stop **only the variant being reset** and save its console
log. Example for baseline (substitute `hardened` throughout for that variant):

```powershell
New-Item -ItemType Directory -Force docker\evidence | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
docker compose stop baseline
docker compose logs --no-color baseline | Out-File -Encoding utf8 "docker\evidence\baseline-$stamp.log"
docker compose run --rm --no-deps baseline reset --confirm-demo-reset
docker compose cp baseline:/evidence/. docker\evidence\baseline-archives
docker compose start baseline
```

Reset obtains an exclusive working-volume lock. It first archives a consistent
bank backup (including reviews), the audit/trace files and origin metadata into the
variant's `/evidence/before-reset-...` directory, then restores only that
variant's `/state/bank.db` from the hash-checked immutable input. Archive failures
stop the reset. A running service prevents reset. The other bank and all
originals remain unchanged. Preserve exports privately; logs are not redacted.

Do not use `docker compose down -v`, delete Docker volumes, run `bank.seed` or
run step setup commands as a reset. Volume deletion would discard demo evidence
and CLI sign-ins. Ordinary stop/down retains all six volumes:

```powershell
docker compose stop
# Or remove only the stopped containers/network, keeping volumes:
docker compose down
```

Baseline MCP uses stdout for JSON-RPC, so its trace is written to
`/state/trace.log`, not console stdout. Hardened traces use container console
logs and its authorization audit uses `/state/authorization.jsonl`.

## Offline validation

No model calls are required:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_container_demo.py
# Also runs Linux-exclusive reset/locking tests; mounts only scripts read-only.
docker run --rm --network none --mount "type=bind,source=$((Get-Location).Path)\scripts,target=/checks,readonly" python:3.13-slim-bookworm python -m unittest discover -s /checks -p test_container_demo.py
```

The research runtime is not installed into the second test container: these
tests use disposable minimal banks and mock only the existing fixture/key
validators. Existing Step 6 tests cover those validators separately.

### Observed validation: 12 December 2026

- Both targets built with the offline wheelhouse, pip's normal resolver and
  `pip check`; no broken requirements. Runtime: Python 3.13.18, Azure CLI 2.94.1.
- Ten Linux lifecycle tests passed, including exclusive reset, archive
  preservation, changed input detection and server-failure shutdown.
- Twenty-eight existing Step 6 tests passed in the research environment.
- Both services became healthy, both published UI health URLs returned 200,
  and restart after reset also passed.
- Baseline initial UI render and a real stdio MCP read passed (23 tools).
  Hardened factory imports and unauthenticated MCP 401 passed. Hardened initial
  sign-in UI rendered with login initiation mocked; real login is untested here.
- Separate working volumes and a non-root image without bank bytes/root
  `.env` were checked. Actual reset/export commands succeeded for both variants;
  both restored banks were byte-identical to the immutable input.
- Original selected backup and private input remain byte-identical. Both
  validation containers were stopped cleanly, retaining images and volumes.

Private records are in ignored `docker\evidence`, including the successful
build, health, smoke/reset logs, runtime package list and reset archives. Initial
online attempts failed with package-network TLS/metadata errors; an offline
resolution attempt correctly refused an incompatible wheel before packaging
25.0 was added. Certificate verification was never disabled.

**Still required:** your real Foundry CLI sign-ins, Entra employee sign-in,
paid-model availability, all manual prompt outcomes and screenshots. This is
packaging/startup validation, not a new exploit/ASR or benign-functionality run.
