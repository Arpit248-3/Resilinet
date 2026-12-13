# Test matrix

## Before implementation

From the workspace root, after an empty clone and git fetch --all --tags

| Command | Observed result |
| --- | --- |
| git status -sb, git branch -avv, git rev-list --all --count, git ls-remote origin | unborn branch, zero commits, no remote refs |
| gh api repos/Arpit248-3/Resilinet/branches and gh api repos/Arpit248-3/Resilinet/pulls?state=all | empty |
| python -m pytest -q | zero tests, exit 5 |
| python -m uvicorn backend.main:app --host 127.0.0.1 --port 18061 | import failed, backend missing |
| python -c "from backend.main import app; print(app.openapi()['paths'])" | same error, no schema |
| npm.cmd run build | ENOENT package.json, Windows exit -4058 |

These are absence checks. No pre-existing regression suite failed. Future gates require file-backed SQLite, independent connections, persisted assertions, failure injection and an explicit count of passed, skipped and failed tests. Test fixtures must never be activated as production engines.
