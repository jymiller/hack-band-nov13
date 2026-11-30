# Spec checks (tester-owned)

Checks written from stage-1.md. All are black-box except `test_support_module.py`, which calls
the public functions of `dossier_service.support` (skipped when that module is absent).

Needs: the harness venv (pytest, httpx) and the kickoff mock web (used read-only as the fake provider).

Run from the repository root, one run at a time. Choose how the service is started:

    VENV=../sf-buildathon-2026/.venv/bin/python
    # A: a built image (the tests run it with docker)
    SPEC_IMAGE=dossier-s1 $VENV -m pytest stage-1/tests/spec -p no:cacheprovider
    # B: a local command; PORT and the provider variables are set for it
    SPEC_CMD='python -m app' SPEC_CWD=stage-1 $VENV -m pytest stage-1/tests/spec -p no:cacheprovider
    # C: a running service already pointed at the fake web on SPEC_WEB_PORT (default 18099)
    SPEC_BASE_URL=http://127.0.0.1:8080 $VENV -m pytest stage-1/tests/spec -p no:cacheprovider

`MOCKWEB_DIR` overrides the location of `challenges/dossier/web`.
