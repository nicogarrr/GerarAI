"""Blue-green frontend: fake docker/curl on PATH, no VM, no network.

Proves the swap order (candidate healthy without the alias before Caddy
traffic moves), the rollback on a failed public check, and the fail-closed
guards (env under final-*, two live frontends, alias leaking into the
candidate render). Also pins the preflight binding pool 3300-3302.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "ops" / "blue-green-frontend.sh"
PREFLIGHT = HERE / "ops" / "frontend_preflight.py"
FIXTURE = HERE / "fixtures" / "frontend-preflight.json"
SHA = "a" * 40
LIVE = "live-main-bbbbbbbb-frontend-oracle-1"
CANDIDATE = "live-main-aaaaaaaa-frontend-oracle-1"

FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  "compose version --short") echo "v2.32.0" ;;
  "network inspect"*) exit 0 ;;
  "container inspect"*) [ "${FAKE_CANDIDATE_EXISTS:-0}" = "1" ] && exit 0 || exit 1 ;;
  "ps --filter"*)
    for i in $(seq 1 "${FAKE_LIVE_COUNT:-1}"); do echo "$FAKE_LIVE"; done ;;
  "port "*) echo "127.0.0.1:${FAKE_LIVE_PORT:-3300}" ;;
  *" config")
    echo "    ports:"
    echo '      - published: "'"$FRONTEND_CANDIDATE_PORT"'"'
    [ "${FAKE_RENDER_ALIAS:-0}" = "1" ] && echo "        aliases: [gerarai-frontend]"
    true ;;
  *) exit 0 ;;
esac
"""

FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$FAKE_LOG"
if [ "${FAKE_PUBLIC_FAIL:-0}" = "1" ]; then
  case "$*" in *gerarai.es*) exit 22 ;; esac
fi
exit 0
"""


class BlueGreenCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.bin = root / "bin"
        self.bin.mkdir()
        for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
            path = self.bin / name
            path.write_text(body)
            path.chmod(0o755)
        self.env_dir = root / "config" / "gerarai"
        self.env_dir.mkdir(parents=True)
        env_file = self.env_dir / ".env.frontend.production"
        env_file.write_text(
            "NEXT_PUBLIC_APP_URL=https://gerarai.es\n"
            "NEXT_PUBLIC_SITE_URL=https://gerarai.es\n"
            "BETTER_AUTH_SECRET=test-only\n"
            "RESEARCH_AUTH_SECRET=test-only\n"
        )
        env_file.chmod(0o600)
        self.log = root / "calls.log"
        self.log.write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args, **extra):
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "FAKE_LOG": str(self.log),
            "FAKE_LIVE": LIVE,
            "GERARAI_ENV_DIR": str(self.env_dir),
            "GERARAI_MIN_FREE_GB": "0",
            "GERARAI_SWAP_GRACE_S": "0",
            **extra,
        }
        if "FRONTEND_ENV_FILE" not in extra:
            env.pop("FRONTEND_ENV_FILE", None)
        return subprocess.run(
            ["bash", str(SCRIPT), "--sha", SHA, *args],
            capture_output=True, text=True, timeout=30, env=env,
        )

    def calls(self):
        return self.log.read_text().splitlines()

    def test_dry_run_touches_nothing(self):
        run = self.run_script()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("dry-run", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_apply_swaps_alias_only_after_candidate_smoke(self):
        run = self.run_script("--apply")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        calls = self.calls()
        joined = "\n".join(calls)
        # Candidate on the free pool port (live holds 3300), no alias yet.
        self.assertIn("up -d --no-build --wait", joined)
        smoke = next(i for i, c in enumerate(calls) if "127.0.0.1:3301/sign-in" in c)
        connect = next(i for i, c in enumerate(calls)
                       if f"network connect --alias gerarai-frontend cavaai_default {CANDIDATE}" in c)
        disconnect = next(i for i, c in enumerate(calls)
                          if f"network disconnect cavaai_default {LIVE}" in c)
        stop = next(i for i, c in enumerate(calls) if c == f"docker stop {LIVE}")
        self.assertLess(smoke, connect)
        self.assertLess(connect, disconnect)
        self.assertLess(disconnect, stop)
        self.assertIn("OK:", run.stdout)

    def test_public_failure_rolls_back_alias_to_live(self):
        run = self.run_script("--apply", FAKE_PUBLIC_FAIL="1")
        self.assertEqual(run.returncode, 1)
        joined = "\n".join(self.calls())
        self.assertIn(f"network connect --alias gerarai-frontend cavaai_default {LIVE}", joined)
        self.assertIn(f"network disconnect cavaai_default {CANDIDATE}", joined)
        self.assertNotIn(f"docker stop {LIVE}", joined)

    def test_env_under_final_dir_is_refused(self):
        final = Path(self.tmp.name) / "final-20261216"
        final.mkdir()
        env_file = final / ".env.frontend.production"
        env_file.write_text("NEXT_PUBLIC_APP_URL=https://gerarai.es\n")
        env_file.chmod(0o600)
        run = self.run_script("--apply", FRONTEND_ENV_FILE=str(env_file))
        self.assertEqual(run.returncode, 1)
        self.assertIn("final-*", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_two_live_frontends_fail_closed(self):
        run = self.run_script("--apply", FAKE_LIVE_COUNT="2")
        self.assertEqual(run.returncode, 1)
        self.assertIn("frontends vivos=2", run.stdout)
        self.assertNotIn("network connect", "\n".join(self.calls()))

    def test_alias_in_candidate_render_aborts_before_up(self):
        run = self.run_script("--apply", FAKE_RENDER_ALIAS="1")
        self.assertEqual(run.returncode, 1)
        self.assertIn("!override no aplicado", run.stdout)
        self.assertNotIn("up -d", "\n".join(self.calls()))

    def test_candidate_port_rotates_around_live(self):
        run = self.run_script("--apply", FAKE_LIVE_PORT="3301")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("127.0.0.1:3300/sign-in", "\n".join(self.calls()))


class PreflightBindingPool(unittest.TestCase):
    def invoke(self, binding):
        data = json.loads(FIXTURE.read_bytes())
        data["live"]["binding"] = binding
        return subprocess.run(
            [sys.executable, "-B", "-S", str(PREFLIGHT), "--plan"],
            input=json.dumps(data).encode(), capture_output=True, timeout=10,
        )

    def test_pool_ports_pass_and_outside_pool_blocks(self):
        for port in (3300, 3301, 3302):
            with self.subTest(port=port):
                run = self.invoke(f"127.0.0.1:{port}:3000")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout)["blockers"], [])
        run = self.invoke("127.0.0.1:3303:3000")
        self.assertEqual(run.returncode, 1)
        self.assertIn("unexpected_live_topology", json.loads(run.stdout)["blockers"])


if __name__ == "__main__":
    unittest.main()
