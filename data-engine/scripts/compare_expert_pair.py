"""Offline paired comparison: no network, models, credentials or application boot."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from eval_cerebro_bench import G, grade_dir, load_cases, missing_required_facts

CASES = Path(__file__).resolve().parents[1] / "evals/cerebro/expert_pair_v1/cases.jsonl"


def keyed(rows: list[dict]) -> dict[str, dict]:
    out = {}
    for row in rows:
        if row["id"] in out:
            raise ValueError(f"duplicate case: {row['id']}")
        out[row["id"]] = row
    return out


def snapshot(path: Path) -> dict:
    snap = json.loads((path / "snapshot.json").read_text())
    return {"facts": snap["facts"], "values": sorted(snap["values"]), "texts": sorted(snap["texts"])}


def arm_stats(rows: dict[str, dict], graded: dict[str, dict]) -> dict:
    usage = [u for row in rows.values() for u in row["usage"] if not u["cached"]]
    times = [float(row["latency_s"]) for row in rows.values()]
    return {
        "routes": dict(Counter(graded[i]["route"] for i in rows)),
        "successful_team": sum(row.get("model") == "expert_team" for row in rows.values()),
        "non_team_request_count_distribution": dict(Counter(
            row["llm_requests_constructed"] for row in rows.values() if row.get("model") != "expert_team"
        )),
        "requests_constructed": sum(row["llm_requests_constructed"] for row in rows.values()),
        "noncached_responses_observed": len(usage),
        "input_tokens_observed": sum(u["in"] for u in usage),
        "output_tokens_observed": sum(u["out"] for u in usage),
        "p50_s": G.percentile(times, 0.5),
        "p95_s": G.percentile(times, 0.95),
    }


def pair(cases: dict, before: dict, after: dict, grade_before: dict, grade_after: dict) -> dict:
    expected = set(cases)
    for label, rows in (("off", before), ("on", after)):
        if set(rows) != expected:
            raise ValueError(f"{label}: partial or unexpected cases; missing={sorted(expected - set(rows))}")
    pairs = []
    for key, case in cases.items():
        request = {"question": case["q"], "ticker": case.get("ticker"), "scope": case.get("scope", "portfolio"),
                   "page": case.get("page"), "history": case.get("history", []), "lang": case.get("lang", "es")}
        b, a = before[key], after[key]
        if b.get("request") != request or a.get("request") != request:
            raise ValueError(f"{key}: requests differ from the manifest")
        if b["status"] != 200 or a["status"] != 200:
            raise ValueError(f"{key}: non-200 run")
        if b.get("model") == "expert_team":
            raise ValueError(f"{key}: off arm returned expert_team")
        bq, aq = (all(v for k, v in g[key]["checks"].items() if k != "latencia")
                  for g in (grade_before, grade_after))
        pairs.append({"id": key, "category": case["category"], "off_quality_pass": bq, "on_quality_pass": aq,
                      "on_team_returned": a.get("model") == "expert_team",
                      "off_sources": len(b.get("sources") or []), "on_sources": len(a.get("sources") or [])})
    return {
        "n": len(pairs), "off": arm_stats(before, grade_before), "on": arm_stats(after, grade_after),
        "net_quality_pass_delta": sum(int(r["on_quality_pass"]) - int(r["off_quality_pass"]) for r in pairs),
        "team_returned_on_multi_evidence": sum(r["on_team_returned"] and r["category"] == "multi_evidence" for r in pairs),
        "pairs": pairs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("off", type=Path)
    parser.add_argument("on", type=Path)
    args = parser.parse_args()
    try:
        cases = keyed(load_cases(CASES))
        snaps = {}
        for label, path in (("off", args.off), ("on", args.on)):
            snaps[label] = snapshot(path)
            missing = missing_required_facts(list(cases.values()), snaps[label]["facts"])
            if missing:
                raise ValueError(f"{label}: evidence snapshot lacks required fixture facts: {missing}")
        if snaps["off"] != snaps["on"]:
            raise ValueError("evidence snapshots differ")
        arms = []
        for path in (args.off, args.on):
            if json.loads((path / "run.json").read_text())["stopped"] is not None:
                raise ValueError("at least one run stopped early")
            rows = keyed(load_cases(path / "results.jsonl"))
            if set(rows) != set(cases):
                raise ValueError("partial or unexpected case set")
            grade_dir(path, CASES)
            arms.append((rows, keyed(load_cases(path / "graded.jsonl"))))
        result = pair(cases, arms[0][0], arms[1][0], arms[0][1], arms[1][1])
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(2, f"comparison blocked: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
