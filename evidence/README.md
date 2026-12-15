# Verification evidence

Store sanitized smoke-test or demo artifacts here. Label each with scenario version,
date, command or procedure, and observed result. Use synthetic data only. Never store
raw citizen submissions, credentials, signing keys or identifiable screenshots here.

## Acceptance evidence (`evidence/acceptance/`)

- **Scenario**: `flood-drill` (`cd5601cb-79ba-4cc4-91c0-7dcaeeee0001`, synthetic records only)
- **Date**: 14 December 2026 (post-`aa87b05`)
- **Command**: Connected frontend built with `VITE_DISASTER_ID=cd5601cb-79ba-4cc4-91c0-7dcaeeee0001 npm.cmd run build`, followed by `$env:RESILINET_EVIDENCE = 'evidence/acceptance'; uv run --locked --group browser pytest -q --tb=short browser_tests/test_acceptance.py`
- **Artifacts & observed result**: `local.png` (offline guest IndexedDB capture), `no-route.png` (both simulated routes closed), `verified.png` (`Signature verified`, `0 discrepancies · 2 receipts checked`), and `requests.json` (`159` HTTP API requests: `157` HTTP `200`, `1` `404`, `1` `409`, `0` `5xx`).
