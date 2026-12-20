"""Run the offline Cerebro/Tesis trust smoke gate.

From data-engine/, in the test environment:
    python scripts/eval_research_trust.py

This is a deterministic contract check, not an LLM-quality score.
The production services run against synthetic data and fake model providers.
"""

import os
import subprocess
import sys
from pathlib import Path

SUITES = (
    # Anonymous synthetic retrieval and the answer-service grounding controls.
    "tests/test_eval_grounding_anonymized.py",
    "tests/test_expert_team_citations.py",
    "tests/test_chat990_grounding2.py",
    # Public valuation basis, filing date cutoffs and publication blockers.
    "tests/test_thesis_valuation_basis_f394.py",
    "tests/test_valuation_fact_publication_cutoff.py",
    "tests/test_valuation_gate_contracts.py",
)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", *SUITES]
    return subprocess.run(command, cwd=root, env={**os.environ, "APP_ENV": "test"}, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
