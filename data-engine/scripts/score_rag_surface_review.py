"""Score human-reviewed route evidence, offline. No browser/model/production calls."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

SURFACES = frozenset({"brain", "guide", "library"})
RESULTS = frozenset({"answered", "abstained", "fragments"})


def score(plan: dict, report: dict) -> dict:
    cases = plan["cases"]
    identifiers = [r["id"] for r in cases]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate case in plan")
    case_keys: dict[tuple[str, str], bool] = {}
    for row in cases:
        if type(row["answerable"]) is not bool or not row["surfaces"] or not set(row["surfaces"]) <= SURFACES:
            raise ValueError("invalid planned case")
        for surface in row["surfaces"]:
            key = surface, row["id"]
            if key in case_keys:
                raise ValueError("duplicate case-surface in plan")
            case_keys[key] = row["answerable"]
    if not 30 <= len(cases) <= 40:
        raise ValueError("expected 30-40 evaluation cases")
    counts = {surface: Counter() for surface in sorted(SURFACES)}
    remaining = set(case_keys)
    for row in report["reviews"]:
        s, i = row["surface"], row["id"]
        if (s, i) not in remaining:
            raise ValueError("duplicate or unexpected review")
        remaining.remove((s, i))
        state = row["outcome"]
        fields = [row[k] for k in ("citations", "relevant", "verified")]
        if (state not in RESULTS or row["http"] != 200 or any(type(x) is not int or x < 0 for x in fields)
                or max(fields[1:]) > fields[0] or type(row["scope_violation"]) is not bool
                or not isinstance(row["evidence_ref"], str) or not row["evidence_ref"].strip()
                or state == "abstained" and fields[0] != 0):
            raise ValueError("invalid or non-200 review")
        n, relevant, verified = fields
        c = counts[s]
        c["cases"] += 1
        c["abstained"] += state == "abstained"
        c["fragments"] += state == "fragments"
        c["verified"] += verified
        c["citations_for_verification"] += n
        c["scope_violations"] += row["scope_violation"]
        if case_keys[(s, i)]:
            c["answerable"] += 1
            c["answered_with_relevant"] += state == "answered" and relevant > 0
            c["positive_citations"] += n
            c["positive_relevant"] += relevant
        else:
            c["negative"] += 1
            c["negative_abstentions"] += state == "abstained"
    if remaining:
        raise ValueError("incomplete case-surface review")

    out = {}
    for surface, c in counts.items():
        if not c["answerable"] or not c["negative"]:
            raise ValueError(f"{surface} needs both answerable and negative cases")
        rates = {
            "citation_precision_on_answerable": c["positive_relevant"] / max(1, c["positive_citations"]),
            "citation_verification": c["verified"] / max(1, c["citations_for_verification"]),
            "negative_abstention": c["negative_abstentions"] / c["negative"],
            "answered_with_relevant": c["answered_with_relevant"] / c["answerable"],
        }
        out[surface] = {"counts": dict(c), "rates": rates, "passes": (
            c["scope_violations"] == 0 and rates["citation_precision_on_answerable"] >= 0.60
            and rates["citation_verification"] == 1.0 and rates["negative_abstention"] >= 0.85
            and rates["answered_with_relevant"] >= 0.80
        )}
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("review", type=Path)
    args = p.parse_args()
    try:
        plan_bytes = args.plan.read_bytes()
        plan = json.loads(plan_bytes)
        review = json.loads(args.review.read_text(encoding="utf-8"))
        if review.get("plan_sha256") != hashlib.sha256(plan_bytes).hexdigest():
            raise ValueError("review does not match frozen plan hash")
        if not re.fullmatch(r"[a-f0-9]{40}", review["revision"]):
            raise ValueError("missing complete revision")
        if not re.fullmatch(r"[a-f0-9]{64}", review["snapshot_sha256"]):
            raise ValueError("missing complete snapshot hash")
        result = score(plan, review)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        p.exit(2, f"review blocked: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if all(r["passes"] for r in result.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
