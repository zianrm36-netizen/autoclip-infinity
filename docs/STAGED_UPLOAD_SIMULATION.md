# Staged Upload — Local Simulation

**Status:** Local policy simulator and fault-injection tests; not a Drive implementation.

## Scope and isolation

`scripts/staged_upload_simulator.py` uses an in-memory dictionary as a disposable fake backend. It does not call rclone, Google Drive, the Bridge, FFmpeg, or any network service. It does not read or write project INPUT/OUTPUT data.

The simulator exists to test state transitions and fail-closed decisions before any disposable Drive experiment is considered. Its promotion outcomes (`complete`, `fail_before`, `partial`, and `lost_response`) are injected test scenarios. They do not establish how Google Drive or rclone actually moves folders.

## Safety invariants exercised

- Staging paths are unique per job, task, and attempt.
- Existing staging paths are not reused.
- Existing objects cannot be overwritten.
- Only the exact expected inventory with matching sizes and SHA-256 values can be verified.
- The success manifest is published only after staging verification and must read back unchanged before promotion.
- Promotion is blocked when the final path already exists or capacity is insufficient.
- Lost responses are reconciled by read-only exact-content comparison.
- Partial or ambiguous promotion remains unresolved; staging and final data are preserved.
- No cleanup or deletion behavior exists in the simulator.

## Test coverage

Run with Python 3.11 or newer:

```bash
python -m py_compile scripts/staged_upload_simulator.py scripts/test_staged_upload_simulator.py
python -m unittest scripts.test_staged_upload_simulator -v
```

The isolated GitHub Actions workflow `.github/workflows/staged-upload-simulation.yml` runs only these local tests. It has read-only repository permissions and no Drive secrets, Bridge credentials, or queue-polling step.

## What this does not prove

Passing these tests does not prove atomic Google Drive folder moves, server-side move behavior, quota reporting accuracy, remote visibility during promotion, or behavior under real network interruption. Those require a separately approved disposable Drive experiment. Production Cloud Runner behavior remains unchanged until then.
