import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "pip_audit_gate", Path(__file__).resolve().parents[2] / "scripts" / "pip_audit_gate.py"
)
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

CLEAN = json.dumps({"dependencies": [{"name": "fixture", "version": "1", "vulns": []}], "fixes": []})
VULNERABLE = json.dumps({"dependencies": [{"name": "fixture", "version": "1", "vulns": [{"id": "TEST-1"}]}]})
TRANSPORT = "requests.exceptions.ReadTimeout: HTTPSConnectionPool(host='pypi.org', port=443): Read timed out. (read timeout=30)"


def result(code=0, stdout=CLEAN, stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


def exercise(tmp_path, sequence, **kwargs):
    calls, delays = [], []

    def run(command, **options):
        calls.append((command, options))
        item = sequence[len(calls) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    rc = gate.run_audit(run=run, sleep=delays.append, output_dir=tmp_path, **kwargs)
    return rc, calls, delays


def test_transient_recovers_and_keeps_both_logs(tmp_path):
    rc, calls, delays = exercise(tmp_path, [result(1, "", TRANSPORT), result()])
    assert rc == 0 and len(calls) == 2 and delays == [5]
    assert (tmp_path / "attempt-1.stderr").read_text() == TRANSPORT
    assert (tmp_path / "attempt-2.stdout").read_text() == CLEAN
    command, options = calls[0]
    assert command == [
        gate.sys.executable,
        "-m",
        "pip_audit",
        "-r",
        "data-engine/requirements.txt",
        "--format",
        "json",
        "--timeout",
        "30",
    ]
    assert options == {"capture_output": True, "text": True, "timeout": 180}


def test_transient_exhausted_stays_red(tmp_path):
    rc, calls, delays = exercise(tmp_path, [result(1, "", TRANSPORT)] * 3)
    assert rc == 1 and len(calls) == 3 and delays == [5, 10]
    assert len(list(tmp_path.iterdir())) == 6


@pytest.mark.parametrize("code", [0, 1])
def test_advisory_fails_immediately_even_with_transport_text(tmp_path, code):
    rc, calls, delays = exercise(tmp_path, [result(code, VULNERABLE, TRANSPORT)])
    assert rc == 1 and len(calls) == 1 and not delays


@pytest.mark.parametrize(
    "failure",
    [
        result(1, "", "resolution failed"),
        result(1, CLEAN),
        result(1, "", TRANSPORT.replace("pypi.org", "other.example")),
        result(0, "", TRANSPORT),
        result(1, "", "unknown error"),
    ],
)
def test_unknown_resolution_or_inconsistent_exit_fails(tmp_path, failure):
    rc, calls, delays = exercise(tmp_path, [failure])
    assert rc == 1 and len(calls) == 1 and not delays


@pytest.mark.parametrize(
    "report",
    [
        "",
        "bad json",
        "null",
        "[]",
        "{}",
        '{"dependencies":[]}',
        CLEAN[:-1] + ',"error":"incomplete"}',
        '{"dependencies":[null]}',
        '{"dependencies":[{"name":"x","version":"1","skip_reason":"not found","vulns":[]}]}',
        '{"dependencies":[{"name":"","version":"1","vulns":[]}]}',
        '{"dependencies":[{"name":"x","version":null,"vulns":[]}]}',
        '{"dependencies":[{"name":"x","version":"1","vulns":null}]}',
        '{"dependencies":[{"name":"x","version":"1","vulns":[{}]}]}',
        '{"dependencies":[{"name":"x","version":"1","vulns":[null]}]}',
    ],
)
def test_malformed_or_partial_report_fails_closed(tmp_path, report):
    rc, calls, delays = exercise(tmp_path, [result(0, report)])
    assert rc == 1 and len(calls) == 1 and not delays


def test_malformed_report_never_retried_despite_timeout(tmp_path):
    rc, calls, delays = exercise(tmp_path, [result(1, "{broken", TRANSPORT)])
    assert rc == 1 and len(calls) == 1 and not delays


def test_global_timeout_before_attempt(tmp_path):
    rc, calls, _ = exercise(tmp_path, [], budget=0)
    assert rc == 1 and not calls


def test_global_timeout_during_attempt_rejects_even_clean_report(tmp_path):
    ticks = iter([0, 0, 601])
    rc, calls, _ = exercise(tmp_path, [result()], clock=lambda: next(ticks))
    assert rc == 1 and len(calls) == 1


def test_global_timeout_before_backoff(tmp_path):
    ticks = iter([0, 0, 598, 598])
    rc, calls, delays = exercise(tmp_path, [result(1, "", TRANSPORT)], clock=lambda: next(ticks))
    assert rc == 1 and len(calls) == 1 and not delays


@pytest.mark.parametrize(
    "stdout,stderr", [(b"partial", b"diagnostic"), ("partial", "diagnostic"), (None, None)]
)
def test_process_timeout_fails_and_preserves_partial_logs(tmp_path, stdout, stderr):
    error = subprocess.TimeoutExpired("pip_audit", 180, output=stdout, stderr=stderr)
    rc, calls, delays = exercise(tmp_path, [error])
    assert rc == 1 and len(calls) == 1 and not delays
    assert (tmp_path / "attempt-1.stdout").read_text() == ("partial" if stdout else "")
    assert (tmp_path / "attempt-1.stderr").read_text() == ("diagnostic" if stderr else "")


def test_start_failure_is_red(tmp_path):
    rc, calls, delays = exercise(tmp_path, [OSError("missing executable")])
    assert rc == 1 and len(calls) == 1 and not delays
    assert "missing executable" in (tmp_path / "attempt-1.stderr").read_text()


def test_real_subprocess_cli_clean(tmp_path, monkeypatch):
    # Ejercita captura, comando y salida del proceso real sin depender de PyPI.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pip_audit.py").write_text("import json; print(" + repr(CLEAN) + ")")
    assert gate.run_audit(output_dir=tmp_path / "logs") == 0
    assert json.loads((tmp_path / "logs/attempt-1.stdout").read_text()) == json.loads(CLEAN)


def test_workflow_keeps_gate_blocking_and_uploads_logs():
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text()
    block = workflow.split("      - name: Audit Python dependencies\n", 1)[1].split("\n  e2e:", 1)[0]
    assert "run: python scripts/pip_audit_gate.py" in block
    assert "continue-on-error" not in block
    assert "if: ${{ always() }}" in block
    assert "path: pip-audit-logs/" in block
    assert "uses: actions/upload-artifact@" in block


CPU_REPORT = json.dumps(
    {
        "dependencies": [
            {
                "name": name,
                "skip_reason": f"Dependency not found on PyPI and could not be audited: {name} ({version}+cpu)",
            }
            for name, version in gate.CPU_BASE_VERSIONS.items()
        ]
    }
)
BASE_REPORT = json.dumps(
    {
        "dependencies": [
            {"name": name, "version": version, "vulns": []}
            for name, version in gate.CPU_BASE_VERSIONS.items()
        ]
    }
)


def test_cpu_base_release_audit_must_succeed(tmp_path):
    rc, calls, delays = exercise(tmp_path, [result(0, CPU_REPORT), result(0, BASE_REPORT)])
    assert rc == 0 and len(calls) == 2 and not delays
    assert calls[1][0][-2:] == ["--no-deps", "--disable-pip"]
    assert (tmp_path / "cpu-base-requirements.txt").read_text() == "torch==2.14.1\ntorchvision==0.29.2\n"
    assert (tmp_path / "cpu-base/attempt-1.stdout").read_text() == BASE_REPORT


@pytest.mark.parametrize(
    "secondary",
    [
        result(1, VULNERABLE),
        result(0, CLEAN),
        result(0, CPU_REPORT),
        result(0, "{broken"),
        result(1, "", "unknown failure"),
    ],
)
def test_cpu_base_failure_incomplete_or_wrong_versions_stays_red(tmp_path, secondary):
    rc, calls, _ = exercise(tmp_path, [result(0, CPU_REPORT), secondary])
    assert rc == 1 and len(calls) == 2


def test_cpu_base_transport_retry_is_still_bounded(tmp_path):
    rc, calls, delays = exercise(
        tmp_path, [result(0, CPU_REPORT), result(1, "", TRANSPORT), result(0, BASE_REPORT)]
    )
    assert rc == 0 and len(calls) == 3 and delays == [5]


@pytest.mark.parametrize(
    "text",
    [
        "{}",
        "null",
        "[]",
        "{broken",
        '{"dependencies":[null]}',
        CPU_REPORT.replace("2.14.1+cpu", "2.14.0+cpu"),
        CPU_REPORT.replace("torchvision", "other"),
        json.dumps({"dependencies": json.loads(CPU_REPORT)["dependencies"] * 2}),
    ],
)
def test_cpu_skips_are_exact_not_generic_allowlist(text):
    assert gate.cpu_base_requirements(text) == []


def test_cpu_skips_with_nonzero_exit_do_not_start_secondary_audit(tmp_path):
    rc, calls, delays = exercise(tmp_path, [result(1, CPU_REPORT)])
    assert rc == 1 and len(calls) == 1 and not delays
    assert not (tmp_path / "cpu-base-requirements.txt").exists()


def pyproject(tmp_path, spec='>=3.12,<3.13'):
    file = tmp_path / "pyproject.toml"
    file.write_text(f'[project]\nrequires-python = "{spec}"\n')
    return file


def test_interpreter_outside_requires_python_stays_red_without_auditing(tmp_path, capsys):
    rc, calls, delays = exercise(
        tmp_path, [result()], _pyproject=pyproject(tmp_path), _version_info=(3, 10, 12)
    )
    assert rc == 1 and calls == [] and delays == []
    assert "3.10.12" in capsys.readouterr().err


def test_interpreter_inside_requires_python_audits(tmp_path):
    rc, calls, _ = exercise(
        tmp_path, [result()], _pyproject=pyproject(tmp_path), _version_info=(3, 12, 9)
    )
    assert rc == 0 and len(calls) == 1


def test_interpreter_boundaries_of_requires_python(tmp_path):
    spec = '>=3.12,<3.13'
    low = gate.check_interpreter(pyproject(tmp_path, spec), (3, 11, 9), stderr=None)
    high = gate.check_interpreter(pyproject(tmp_path, spec), (3, 13, 0), stderr=None)
    inside = gate.check_interpreter(pyproject(tmp_path, spec), (3, 12, 9), stderr=None)
    assert low is False and high is False and inside is True
    # Sin cota superior, un Python mayor satisface la restriccion.
    assert gate.check_interpreter(pyproject(tmp_path, '>=3.12.1'), (3, 13, 0), stderr=None) is True
    assert gate.check_interpreter(pyproject(tmp_path, '>=3.12.1'), (3, 12, 0), stderr=None) is False


def test_missing_or_unknown_requires_python_stays_red(tmp_path, capsys):
    missing = tmp_path / "nope.toml"
    assert gate.check_interpreter(missing, (3, 12, 9), stderr=None) is False
    weird = pyproject(tmp_path, "~=3.12")
    assert gate.check_interpreter(weird, (3, 12, 9), stderr=None) is False
    empty = pyproject(tmp_path, "")
    file = tmp_path / "pyproject.toml"
    file.write_text("[project]\n")
    assert gate.check_interpreter(file, (3, 12, 9), stderr=None) is False


def test_real_project_pyproject_accepts_ci_interpreter():
    assert gate.check_interpreter(gate._PYPROJECT, (3, 12, 9), stderr=None) is True
    assert gate.check_interpreter(gate._PYPROJECT, (3, 10, 12), stderr=None) is False


def test_pyproject_with_non_utf8_bytes_stays_red(tmp_path):
    file = tmp_path / "pyproject.toml"
    file.write_bytes(b'[project]\nrequires-python = ">=3.12\xff\xfe"\n')
    assert gate.check_interpreter(file, (3, 12, 9), stderr=None) is False


VULNS_QA = json.dumps({"dependencies": [
    {"name": "anyio", "version": "4.12.1", "vulns": [{"id": "PYSEC-1"}]},
    {"name": "pillow", "version": "12.3.0", "vulns": [{"id": "PYSEC-2"}]},
], "fixes": []})


def test_ignored_pins_waive_only_the_exact_pinned_version(tmp_path):
    # Keep version matching independent of the wall clock. Expiry is
    # asserted separately on both sides of the production deadline.
    def audit(report):
        return exercise(
            tmp_path, [result(1, report)],
            _ignored_pins={"anyio": "4.12.1", "pillow": "12.3.0"},
            _today=lambda: gate.QA_AGENTS_IGNORED_PINS_SINCE,
        )[0]

    rc = audit(VULNS_QA)
    assert rc == 0
    # Otra version del mismo paquete con advisories sigue en rojo.
    moved = VULNS_QA.replace('"12.3.0"', '"12.4.0"')
    rc = audit(moved)
    assert rc == 1
    # Otro paquete con advisories sigue en rojo.
    other = VULNS_QA.replace('"anyio"', '"starlette"')
    rc = audit(other)
    assert rc == 1


def test_ignored_pins_do_not_leak_into_strict_audit(tmp_path):
    rc, _, _ = exercise(tmp_path, [result(1, VULNERABLE)])
    assert rc == 1


def test_real_qa_agents_pins_match_current_advisories():
    # La tabla de excepciones va por pin exacto: si browser-use cambia sus
    # pins, las entradas viejas quedan huerfanas y las nuevas versiones se
    # auditan en serio. Este test fija que la tabla sigue siendo la de
    # browser-use 0.13.14 (la del requirements).
    assert set(gate.QA_AGENTS_IGNORED_PINS) == {"anyio", "mcp", "pillow", "pypdf"}


@pytest.mark.parametrize(
    ("code", "report"),
    [(1, CLEAN), (0, VULNS_QA)],
    ids=["error-without-advisories", "success-with-advisories"],
)
@pytest.mark.parametrize("after_expiry", [False, True])
def test_ignored_pins_never_accept_contradictory_evidence(tmp_path, code, report, after_expiry):
    from datetime import date

    day = date(2026, 12, 19) if after_expiry else date(2026, 12, 10)
    rc, calls, _ = exercise(
        tmp_path, [result(code, report)],
        _ignored_pins=dict(gate.QA_AGENTS_IGNORED_PINS), _today=lambda: day,
    )
    assert rc == 1 and len(calls) == 1


def test_clean_qa_report_needs_no_waiver_after_expiry(tmp_path):
    from datetime import date

    rc, _, _ = exercise(
        tmp_path, [result(0, CLEAN)],
        _ignored_pins=dict(gate.QA_AGENTS_IGNORED_PINS), _today=lambda: date(2026, 12, 19),
    )
    assert rc == 0


def test_ignored_pins_crash_exit_code_stays_red(tmp_path):
    # Un returncode 2 (crash de pip-audit) con JSON completo y limpio-via-
    # excepciones NO es evidencia: sin el chequeo de returncode quedaba verde.
    rc, calls, _ = exercise(
        tmp_path, [result(2, VULNS_QA)], _ignored_pins={"anyio": "4.12.1", "pillow": "12.3.0"}
    )
    assert rc == 1 and len(calls) == 1
    # Tambien con un informe sin advisories: un 2 nunca es verde.
    rc, calls, _ = exercise(
        tmp_path, [result(2, CLEAN)], _ignored_pins={"anyio": "4.12.1"}
    )
    assert rc == 1 and len(calls) == 1


def test_ignored_pins_valid_exit_codes_pass(tmp_path):
    # 1 es el codigo de pip-audit cuando hay advisories (los que se excepcionan).
    rc, _, _ = exercise(
        tmp_path, [result(1, VULNS_QA)], _ignored_pins={"anyio": "4.12.1", "pillow": "12.3.0"},
        _today=lambda: gate.QA_AGENTS_IGNORED_PINS_SINCE,
    )
    assert rc == 0
    # 0 si la resolucion ya viene limpia.
    rc, _, _ = exercise(tmp_path, [result(0, CLEAN)], _ignored_pins={"anyio": "4.12.1"})
    assert rc == 0


def test_ignored_pins_clock_phases(tmp_path, capsys):
    """Reloj inyectable: antes del aviso, en ventana de aviso, tras caducidad."""
    from datetime import date

    pins = dict(gate.QA_AGENTS_IGNORED_PINS)

    def run(day):
        return exercise(
            tmp_path, [result(1, VULNS_QA)], _ignored_pins=pins,
            _today=lambda: day,
        )[0]

    # Antes de la ventana de aviso: verde y sin AVISO.
    assert run(date(2026, 11, 18)) == 0
    assert "AVISO" not in capsys.readouterr().err
    assert run(date(2026, 12, 3)) == 0
    assert "AVISO" not in capsys.readouterr().err
    # Ventana de aviso (14 dias antes): verde, AVISO datado en stderr.
    assert run(date(2026, 12, 4)) == 0
    err = capsys.readouterr().err
    assert "AVISO" in err and "2026-12-18" in err
    assert run(date(2026, 12, 18)) == 0
    assert "AVISO" in capsys.readouterr().err
    # Tras la fecha: rojo, y el mensaje dice alta, las 4 entradas y que hacer.
    assert run(date(2026, 12, 19)) == 1
    err = capsys.readouterr().err
    assert "alta 2026-11-18" in err
    for name in ("anyio", "mcp", "pillow", "pypdf"):
        assert name in err
    assert "browser-use" in err


def test_expiry_never_touches_the_strict_audit(tmp_path):
    # Sin _ignored_pins el reloj no existe: la auditoria estricta de
    # data-engine da el mismo veredicto antes y despues de la fecha.
    from datetime import date

    future = lambda: date(2027, 6, 1)  # noqa: E731
    rc, _, _ = exercise(tmp_path, [result(0, CLEAN)], _today=future)
    assert rc == 0
    rc, _, _ = exercise(tmp_path, [result(1, VULNERABLE)], _today=future)
    assert rc == 1


def test_ignored_pins_review_date_is_real_and_future_of_registration():
    from datetime import date

    assert date(2026, 11, 18) == gate.QA_AGENTS_IGNORED_PINS_SINCE
    assert gate.QA_AGENTS_IGNORED_PINS_REVIEW >= gate.QA_AGENTS_IGNORED_PINS_SINCE
