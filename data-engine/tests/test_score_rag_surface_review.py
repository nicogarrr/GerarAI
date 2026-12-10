import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from score_rag_surface_review import SURFACES, score  # noqa: E402


def fixture():
    cases, reviews = [], []
    for i in range(35):
        cases.append({"id": str(i), "surfaces": list(SURFACES), "answerable": i < 27})
        for s in SURFACES:
            n = int(i < 27)
            reviews.append({"id": str(i), "surface": s, "http": 200, "outcome": "answered" if n else "abstained",
                            "citations": n, "relevant": n, "verified": n, "scope_violation": False,
                            "evidence_ref": f"synthetic-{i}"})
    return {"cases": cases}, {"reviews": reviews}


class SurfaceReviewTests(unittest.TestCase):
    def test_all_three_pass(self):
        self.assertTrue(all(entry["passes"] for entry in score(*fixture()).values()))

    def test_scope_violation_never_passes(self):
        p, r = fixture()
        record = r["reviews"][0]
        record["scope_violation"] = True
        self.assertFalse(score(p, r)[record["surface"]]["passes"])

    def test_missing_or_timeout_cannot_count_as_abstention(self):
        p, r = fixture()
        removed = r["reviews"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            score(p, r)
        r["reviews"].append({**removed, "http": 504})
        with self.assertRaisesRegex(ValueError, "non-200"):
            score(p, r)

    def test_fragments_are_not_abstentions(self):
        p, r = fixture()
        bad = [x for x in r["reviews"] if x["surface"] == "library" and x["outcome"] == "abstained"]
        for item in bad[:2]:
            item.update(outcome="fragments", citations=1, verified=1)
        self.assertEqual(score(p, r)["library"]["rates"]["negative_abstention"], 0.75)
        self.assertFalse(score(p, r)["library"]["passes"])

    def test_partial_verification_never_passes(self):
        p, r = fixture()
        target = [x for x in r["reviews"] if x["outcome"] == "answered" and x["citations"] > 0][0]
        target["verified"] = target["citations"] - 1 if target["citations"] > 1 else 0
        target["citations"] = 2
        target["relevant"] = 2
        target["verified"] = 1
        self.assertFalse(score(p, r)[target["surface"]]["passes"])

    def test_abstained_with_citations_is_invalid(self):
        p, r = fixture()
        target = [x for x in r["reviews"] if x["outcome"] == "abstained"][0]
        target["citations"] = 1
        with self.assertRaisesRegex(ValueError, "invalid"):
            score(p, r)
