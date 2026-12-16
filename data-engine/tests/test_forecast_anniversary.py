"""Una previsión del día 31 no se puede evaluar ya el 28."""

from __future__ import annotations

import json
from datetime import date

import pytest

from app.services import expert_bench, nota_tesis


@pytest.mark.parametrize("writer", [expert_bench, nota_tesis])
@pytest.mark.parametrize(("start", "year_one", "year_three"), [
    ("2023-01-31", "2024-01-31", "2026-01-31"),
    ("2024-02-29", "2025-02-28", "2027-02-28"),
    ("2023-02-28", "2024-02-28", "2026-02-28"),
    ("2024-04-30", "2025-04-30", "2027-04-30"),
    ("2024-09-29", "2025-09-29", "2027-09-29"),
    ("2024-12-31", "2025-12-31", "2027-12-31"),
])
def test_forecast_uses_calendar_anniversary(writer, start, year_one, year_three):
    options = (
        {"scenarios": {}, "weighted": None, "probability_choice": None, "kill_switches": [], "claims": []}
        if writer is expert_bench
        else {"value_per_share": {}, "irr5": None, "analyst": None}
    )
    row = writer.forecast_record(
        ticker="DEMO", as_of=date.fromisoformat(start), price=100, currency="USD", method=None,
        thesis_fingerprint=None, commit=None, **options,
    )
    assert row["score_at"] == {"1y": year_one, "3y": year_three}


@pytest.mark.parametrize("name", ["analyst", "expert"])
@pytest.mark.parametrize(("horizon", "stored", "cutoff"), [
    (1, "2025-01-28", "2025-01-29"),
    (3, "2027-01-28", "2027-01-30"),
    (1, "2025-02-02", "2025-01-31"),
])
def test_cli_honours_the_anniversary_and_any_later_deadline(
    tmp_path, monkeypatch, capsys, name, horizon, stored, cutoff,
):
    import sys

    from app.core import database, local_date
    from scripts import expert_bench as script
    from scripts import nota_tesis as nt_script

    cli = nt_script if name == "analyst" else script

    class CutoffDate(date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(cutoff)

    monkeypatch.setitem(sys.modules, "expert_bench", script)
    monkeypatch.setattr(cli, "date", CutoffDate)
    monkeypatch.setattr(local_date, "local_today", CutoffDate.today)
    monkeypatch.setattr(database, "SessionLocal", lambda: None)
    monkeypatch.setattr(script, "_session", lambda: None)
    monkeypatch.setattr(script, "_company", lambda *_: pytest.fail("No debe puntuar antes del vencimiento"))
    path = tmp_path / "log.jsonl"
    row = {"as_of": "2024-01-31", "ticker": "DEMO", "score_at": {f"{horizon}y": stored}}
    path.write_text(json.dumps(row))
    cli.main(["forecast-score", "--log", str(path), "--horizon", str(horizon)])
    assert json.loads(capsys.readouterr().out)["scores"] == []

    class OnDueDate(date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(max(stored, f"{2024 + horizon}-01-31"))

    lookups = []
    monkeypatch.setattr(cli, "date", OnDueDate)
    monkeypatch.setattr(local_date, "local_today", OnDueDate.today)
    monkeypatch.setattr(script, "_company", lambda db, ticker: lookups.append(ticker))
    cli.main(["forecast-score", "--log", str(path), "--horizon", str(horizon)])
    assert lookups == ["DEMO"]
