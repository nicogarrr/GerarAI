"""The opt-in must touch only the two publishers and never switch the gate on."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
BASE = REPO / "docker-compose.prod.yml"
OVERLAY = REPO / "infra/lean/compose.seal.arm64.yml"
PREPARE = REPO / "scripts/ops/prepare_thesis_lean.py"
SERVICES = {"backend", "worker-thesis"}
TARGET = "/opt/gerarai-lean"
EXPECTED = {
    "THESIS_LEAN_SEAL_ENABLED": "true",
    "THESIS_LEAN_GATE_ENABLED": "false",
    "THESIS_LEAN_BIN": f"{TARGET}/bin/lean",
}


@pytest.fixture
def prepare():
    spec = importlib.util.spec_from_file_location("prepare_thesis_lean", PREPARE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pinned_release_and_damaged_archive_never_extracts(prepare, tmp_path, monkeypatch):
    assert prepare.ROOT == "lean-4.36.0-linux_aarch64"
    assert prepare.SIZE == 609_060_873
    assert prepare.SHA256 == "35471998152191ef809418ce5bf61f8fc5f209e5e3be05b48bdc4949fdb3e726"
    archive = tmp_path / "fake.tar.zst"
    archive.write_bytes(b"broken")
    monkeypatch.setattr(prepare.subprocess, "run", lambda *a, **k: pytest.fail("unexpected extraction"))
    with pytest.raises(ValueError, match="official"):
        prepare.prepare(archive, tmp_path)
    monkeypatch.setattr(prepare, "SIZE", archive.stat().st_size)
    with pytest.raises(ValueError, match="SHA-256"):
        prepare.prepare(archive, tmp_path)
    assert not (tmp_path / prepare.ROOT).exists()


def test_staging_refuses_existing_or_relative_targets(prepare, tmp_path, monkeypatch):
    archive = tmp_path / "fixture"
    archive.write_bytes(b"local")
    monkeypatch.setattr(prepare, "SIZE", archive.stat().st_size)
    monkeypatch.setattr(prepare, "SHA256", hashlib.sha256(archive.read_bytes()).hexdigest())
    assert prepare.prepare(archive, None) is None
    existing = tmp_path / prepare.ROOT
    existing.mkdir()
    with pytest.raises(ValueError, match="overwrite"):
        prepare.prepare(archive, tmp_path)
    with pytest.raises(ValueError, match="absolute"):
        prepare.prepare(archive, Path("."))


def test_tree_needs_arm64_executable_and_runtime_libraries(prepare, tmp_path):
    binary = tmp_path / "bin/lean"
    binary.parent.mkdir()
    binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00")
    binary.chmod(0o755)
    with pytest.raises(ValueError, match="AArch64"):
        prepare.check_tree(tmp_path)
    binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\x00")
    with pytest.raises(ValueError, match="module"):
        prepare.check_tree(tmp_path)
    for name in prepare.REQUIRED:
        module = tmp_path / name
        module.parent.mkdir(parents=True, exist_ok=True)
        module.write_bytes(b"x")
    prepare.check_tree(tmp_path)
    (tmp_path / "lib/lean/Init.olean.server").unlink()
    with pytest.raises(ValueError, match="module"):
        prepare.check_tree(tmp_path)


def test_overlay_is_explicit_and_never_extends_global_app_environment():
    overlay = yaml.safe_load(OVERLAY.read_text())
    assert set(overlay["services"]) == SERVICES
    assert set(overlay) == {"x-lean-env", "x-lean-runtime", "services"}
    for service in overlay["services"].values():
        assert set(service) == {"volumes", "environment"}
        assert service["environment"] == EXPECTED
        mount, = service["volumes"]
        assert mount["target"] == TARGET and mount["type"] == "bind"
        assert mount["read_only"] is True and mount["bind"]["create_host_path"] is False
        assert mount["source"].startswith("${GERARAI_LEAN_ROOT:?")


def _render(
    tmp_path: Path, *, overlay: bool, host: str | None,
    gate: str | None = None, seal: str | None = None,
):
    binary = os.environ.get("GERARAI_COMPOSE_BIN") or shutil.which("docker-compose")
    if not binary:
        pytest.skip("Set GERARAI_COMPOSE_BIN to a standalone Docker Compose binary")
    # Use the tracked contract and only dummy values; load no real environment
    # file, service configuration, Docker credentials or daemon state.
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "DOCKER_CONFIG": str(tmp_path),
           "COMPOSE_DISABLE_ENV_FILE": "1"}
    for key in re.findall(r"\$\{(\w+):?\?", BASE.read_text()):
        env[key] = "offline-fixture"
    if gate is not None:
        env["THESIS_LEAN_GATE_ENABLED"] = gate
    if seal is not None:
        env["THESIS_LEAN_SEAL_ENABLED"] = seal
    if host is not None:
        env["GERARAI_LEAN_ROOT"] = host
    cmd = [
        binary, "--env-file", os.devnull, "--project-directory", str(tmp_path),
        "-p", "lean-qa", "--profile", "*", "-f", str(BASE),
    ]
    if overlay:
        cmd.extend(["-f", str(OVERLAY)])
    cmd.extend(["config", "--no-env-resolution", "--format", "json"])
    return subprocess.run(cmd, env=env, cwd=tmp_path, check=False, capture_output=True, timeout=20)


@pytest.mark.parametrize("gate", ["false", "true"])
def test_real_compose_renders_only_expected_deltas(tmp_path, gate):
    host = "/qa/lean-4.36.0-linux_aarch64"
    left = _render(tmp_path, overlay=False, host=host, gate=gate)
    right = _render(tmp_path, overlay=True, host=host, gate=gate)
    assert left.returncode == right.returncode == 0
    before = json.loads(left.stdout)["services"]
    after = json.loads(right.stdout)["services"]
    assert before.keys() == after.keys()
    assert {name for name in before if before[name] != after[name]} == SERVICES
    for name in SERVICES:
        original, candidate = before[name], after[name]
        assert {k for k in original.keys() | candidate.keys() if original.get(k) != candidate.get(k)} == {
            "volumes", "environment",
        }
        assert candidate["environment"] == {**original["environment"], **EXPECTED}
        old = {entry["target"]: entry for entry in original["volumes"]}
        new = {entry["target"]: entry for entry in candidate["volumes"]}
        assert TARGET not in old and new.keys() == old.keys() | {TARGET}
        assert all(new[key] == value for key, value in old.items())
        assert new[TARGET] == {
            "type": "bind", "source": host, "target": TARGET, "read_only": True,
            "bind": {"create_host_path": False},
        }


def test_real_compose_rejects_missing_runtime(tmp_path):
    result = _render(tmp_path, overlay=True, host=None, gate="false")
    assert result.returncode != 0 and b"GERARAI_LEAN_ROOT" in result.stderr


def test_integrated_defaults_and_explicit_rollback(tmp_path):
    """Removing the overlay alone is not rollback: the base now opts in."""
    base = _render(tmp_path, overlay=False, host=None)
    off = _render(tmp_path, overlay=False, host=None, seal="false", gate="false")
    canary = _render(
        tmp_path, overlay=True, host="/qa/lean-4.36.0-linux_aarch64", seal="false", gate="false",
    )
    assert base.returncode == off.returncode == canary.returncode == 0
    original, disabled, staged = [json.loads(p.stdout)["services"] for p in (base, off, canary)]
    assert original.keys() == disabled.keys() == staged.keys()
    for name in SERVICES:
        env = original[name]["environment"]
        assert env["THESIS_LEAN_SEAL_ENABLED"] == "true"
        assert env["THESIS_LEAN_GATE_ENABLED"] == "false"
        assert env["THESIS_LEAN_BIN"] == "/opt/lean/bin/lean"
        assert all(mount["target"] != TARGET for mount in original[name]["volumes"])
    for name, service in disabled.items():
        env = service.get("environment", {})
        for flag in ("THESIS_LEAN_SEAL_ENABLED", "THESIS_LEAN_GATE_ENABLED"):
            if flag in original[name].get("environment", {}):
                assert env[flag] == "false"
        if name not in SERVICES:
            assert staged[name] == service
    assert {
        name for name, entry in staged.items()
        if entry.get("environment", {}).get("THESIS_LEAN_SEAL_ENABLED") == "true"
    } == SERVICES
