#!/usr/bin/env python3
"""Offline Oracle frontend plan. JSON in, public verdict out. Never deploys."""

import json
import re
import sys

from rehearsal_guard import full_id, image_id, require

FLOOR = 45 * 1024**3
MAX_BYTES = 16 * 1024


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names.split()), "Unexpected fields")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Duplicate field")
    return result


def sha(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value)
            and value != "0" * 40, "Invalid source SHA")
    return value


def plan(data):
    fields(data, "target_sha free_bytes peak_extra_bytes active_deploys exclusive_window "
                 "readiness live rollback candidate")
    target = sha(data["target_sha"])
    live, rollback, candidate = data["live"], data["rollback"], data["candidate"]
    fields(live, "bundle_sha image_id container_id name network binding cpu_nanos memory_bytes")
    current = sha(live["bundle_sha"])
    require(full_id(live["container_id"]) != "0" * 64, "Null container ID")
    require(image_id(live["image_id"]) != "sha256:" + "0" * 64, "Null rollback image")
    for key in ("free_bytes", "active_deploys"):
        require(type(data[key]) is int and data[key] >= 0, "Invalid count")
    peak = data["peak_extra_bytes"]
    require(peak is None or (type(peak) is int and peak > 0), "Invalid peak")
    require(type(data["exclusive_window"]) is bool, "Invalid window")
    require(data["readiness"] in ("ready", "degraded", "unavailable"), "Invalid status")

    blocked = []
    if current[:8] == target[:8]:
        blocked.append("same_release_or_short_sha_collision")
    if data["active_deploys"] or not data["exclusive_window"]:
        blocked.append("no_exclusive_window")
    if peak is None:
        blocked.append("unknown_peak")
    if data["free_bytes"] - (peak or 0) < FLOOR:
        blocked.append("insufficient_space")
    if data["readiness"] != "ready":
        blocked.append("baseline_" + data["readiness"])
    if (live["name"] != f"live-main-{current[:8]}-frontend-oracle-1"
            or live["network"] != "cavaai_default"
            # Blue-green pool (blue-green-frontend.sh): the live container
            # keeps whichever loopback port it was candidate on.
            or live["binding"] not in {f"127.0.0.1:{port}:3000"
                                       for port in (3300, 3301, 3302)}
            or live["cpu_nanos"] != 1_000_000_000 or live["memory_bytes"] != 1024**3):
        blocked.append("unexpected_live_topology")

    if rollback is not None:
        fields(rollback, "bundle_sha image_id container_id config_recoverable restore_verified")
    if (rollback is None or rollback["config_recoverable"] is not True
            or rollback["restore_verified"] is not True
            or any(rollback[key] != live[key] for key in ("bundle_sha", "image_id", "container_id"))):
        blocked.append("rollback_unverified")

    if candidate is None:
        blocked.append("missing_candidate")
    else:
        fields(candidate, "tag platform image_id expected_image_id bundle_sha sign_in_http healthy")
        actual = image_id(candidate["image_id"])
        if (actual != image_id(candidate["expected_image_id"])
                or actual in (live["image_id"], "sha256:" + "0" * 64)
                or candidate["platform"] != "linux/arm64"
                or candidate["tag"] != f"cavaai-frontend:main-{target[:8]}"):
            blocked.append("candidate_identity_mismatch")
        if (sha(candidate["bundle_sha"]) != target or candidate["healthy"] is not True
                or candidate["sign_in_http"] != 200):
            blocked.append("candidate_smoke_failed")

    return {"mode": "plan", "deploy": False, "scope": "frontend-oracle",
            "project": "live-main-" + target[:8], "target_sha": target,
            "rollback_sha": current, "blockers": blocked}


def main():
    if sys.argv[1:] not in ([], ["--plan"]):
        print("Usage: frontend_preflight.py [--plan] < inventory.json", file=sys.stderr)
        return 2
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        require(len(raw) <= MAX_BYTES, "Oversized inventory")
        result = plan(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique))
    except (ValueError, RecursionError, OSError):
        # Never echo supplied values, input lines, paths or an exception trace.
        print("Invalid offline frontend inventory", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(bool(result["blockers"]))


if __name__ == "__main__":
    sys.exit(main())
