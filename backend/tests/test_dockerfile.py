"""Security and hardening invariants for Dockerfile, CI workflow, and Ruff config."""

import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile"
PUBLISH_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docker-publish.yml"
RUFF_CONFIG = REPO_ROOT / "backend" / "ruff.toml"


def _runtime_stage(text: str) -> str:
    marker = "AS runtime"
    idx = text.find(marker)
    assert idx != -1, "Dockerfile must define a runtime stage"
    return text[idx:]


def test_dockerfile_pins_restic_floor():
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "ARG RESTIC_VERSION=0.20.0" in text


def test_dockerfile_runtime_sets_oci_labels_and_build_args():
    runtime = _runtime_stage(DOCKERFILE.read_text(encoding="utf-8"))
    assert "ARG VERSION=0.0.0" in runtime
    assert "ARG REVISION=unknown" in runtime
    assert (
        'org.opencontainers.image.source="https://github.com/yash91sharma/billa-gates"'
        in runtime
    )
    assert 'org.opencontainers.image.version="${VERSION}"' in runtime
    assert 'org.opencontainers.image.revision="${REVISION}"' in runtime


def test_dockerfile_runtime_strips_pip_and_ensurepip():
    text = DOCKERFILE.read_text(encoding="utf-8")
    runtime = _runtime_stage(text)
    assert "/venv/bin/pip uninstall --yes" in text
    assert "python -m pip uninstall --yes" in runtime
    assert "ensurepip" in runtime


def test_dockerfile_runtime_precompiles_bytecode_and_disables_runtime_writes():
    runtime = _runtime_stage(DOCKERFILE.read_text(encoding="utf-8"))
    assert "compileall" in runtime
    assert "PYTHONDONTWRITEBYTECODE=1" in runtime


def test_dockerfile_runtime_has_localhost_healthcheck():
    runtime = _runtime_stage(DOCKERFILE.read_text(encoding="utf-8"))
    assert "HEALTHCHECK" in runtime
    assert "http://127.0.0.1:12345/api/health" in runtime


def test_dockerfile_runtime_hardens_uvicorn_flags():
    runtime = _runtime_stage(DOCKERFILE.read_text(encoding="utf-8"))
    assert "--no-server-header" in runtime
    assert "--no-proxy-headers" in runtime
    assert "--workers 1" in runtime


def test_dockerfile_runtime_keeps_root_for_nas_backup_reads():
    """Backup container must read arbitrary NAS UIDs and preserve ownership."""
    runtime = _runtime_stage(DOCKERFILE.read_text(encoding="utf-8"))
    assert "\nUSER " not in runtime


def test_publish_workflow_passes_version_and_revision_build_args():
    workflow = PUBLISH_WORKFLOW.read_text(encoding="utf-8")
    assert "VERSION=${{ steps.version.outputs.version }}" in workflow
    assert "REVISION=${{ github.sha }}" in workflow


def test_ruff_enables_bandit_security_rules():
    cfg = tomllib.loads(RUFF_CONFIG.read_text(encoding="utf-8"))
    select = cfg.get("lint", {}).get("select", [])
    assert "S" in select
