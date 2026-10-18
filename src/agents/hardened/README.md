# Hardened agent variants

This directory is reserved for the hardened implementation of the MidTownBank assistant.

## Plan

The hardened agent adds **one control per OWASP taxonomy** (identity, execution,
reasoning, memory, human-related, multi-agent), one at a time, locally. After each
control, the scoped ASR for that taxonomy is measured against the baseline before
the next control is started. The controls, status and procedure are in
[steps/README.md](steps/README.md).

Cloud hosting (Azure SQL, Function App, API Management, Foundry-hosted agent) is
an optional extension, started only after all six controls are measured and the
report is complete. The earlier "maturity staircase" (remote MCP first, then
identity, approvals, guardrails, governance) is no longer the plan; it was an
enterprise-architecture framing that goes beyond the synopsis.

Each step is a separate folder so incremental improvements can be compared instead
of a single monolithic hardening patch.
