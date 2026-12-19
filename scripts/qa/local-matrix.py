"""Arranca los servicios aislados de una corrida, nunca los de producción."""

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "data-engine"


def port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def checked_paths():
    # El stack puede leer .env por su cuenta. Solo se admite un checkout de QA.
    for folder in (ROOT, ENGINE):
        for name in (
            ".env",
            ".env.local",
            ".env.test",
            ".env.test.local",
            ".env.development",
            ".env.development.local",
            ".env.production",
            ".env.production.local",
        ):
            if (folder / name).exists():
                raise SystemExit(
                    f"Usa un checkout desechable sin archivos de entorno ({folder.name}/{name})."
                )


def start(stack, command, *, cwd, env, output, ready):
    log = stack.enter_context(output.open("w+"))
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=log)

    def stop():
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    stack.callback(stop)
    deadline = time.monotonic() + 65
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with urlopen(ready, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, URLError):
            time.sleep(0.25)
    log.seek(0)
    print(log.read()[-4000:], file=sys.stderr)
    raise SystemExit(
        "El servicio local no alcanzó readiness; no se da ninguna celda por ejecutada."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--backend-only", action="store_true")
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--dev-smoke", action="store_true")
    parser.add_argument(
        "--case-prefix",
        help="Ejecuta solo las fixtures cuyo ID empieza por este texto.",
    )
    parser.add_argument(
        "--caddy",
        type=Path,
        help="Binario opcional para montar el Caddyfile versionado en loopback.",
    )
    parser.add_argument("--python", type=Path, default=ENGINE / ".venv/bin/python")
    args = parser.parse_args()
    checked_paths()
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise SystemExit(
            "La matriz requiere una red aislada con solo loopback; usa bubblewrap según el runbook."
        )
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()

    def effective_tree():
        return subprocess.check_output(
            [
                "node",
                "--input-type=module",
                "-e",
                'import {sourceIdentity} from "./scripts/qa/matrix.mjs"; console.log(sourceIdentity(process.cwd()).sourceTree);',
            ],
            cwd=ROOT,
            text=True,
        ).strip()

    effective_tree()
    base_env = {key: os.environ[key] for key in ("PATH", "HOME") if key in os.environ}
    backend_port, front_port, blocked_port = (port() for _ in range(3))
    # El navegador y el runner también verifican el origen. Los procesos no
    # heredan claves, URLs de despliegue ni configuración del shell del usuario.
    sink = f"http://127.0.0.1:{blocked_port}"
    base_env.update(
        {
            "APP_ENV": "test",
            "WORKERS_ENABLED": "false",
            "RESEARCH_AUTH_REQUIRED": "false",
            "PLAN_CURRENCY_ENFORCED": "1",
            "SCREENER_QUOTE_VENDOR": "offline",
            "CAVAAI_ENABLE_VECTOR_INGEST": "0",
            "CAVAAI_ENABLE_VECTOR_CHAT": "0",
            "YAHOO_BRIDGE_GAPS_ENABLED": "false",
            "NON_SEC_FUNDAMENTALS_FALLBACK_ENABLED": "false",
            "ALERT_EMAIL_ENABLED": "false",
            "TELEGRAM_ENABLED": "false",
            "NEXT_TELEMETRY_DISABLED": "1",
            "HTTP_PROXY": sink,
            "HTTPS_PROXY": sink,
            "ALL_PROXY": sink,
            "NO_PROXY": "localhost,127.0.0.1",
            "NODE_USE_ENV_PROXY": "1",
            "REDIS_URL": f"redis://127.0.0.1:{blocked_port}/0",
        }
    )
    backend = f"http://127.0.0.1:{backend_port}"
    frontend = f"http://127.0.0.1:{front_port}"
    with ExitStack() as stack:
        directory = Path(
            stack.enter_context(
                tempfile.TemporaryDirectory(prefix="gerarai-qa-matrix-")
            )
        )
        env = {**base_env, "DATABASE_URL": f"sqlite:///{directory / 'matrix.sqlite'}"}
        backend_env = {
            **env,
            "PYTHONPATH": f"{ENGINE}{os.pathsep}{ROOT / 'scripts/qa'}",
        }
        start(
            stack,
            [
                str(args.python.absolute()),
                "-m",
                "uvicorn",
                "fixture_backend:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(backend_port),
            ],
            cwd=ENGINE,
            env=backend_env,
            output=directory / "engine.log",
            ready=backend + "/health",
        )
        command = ["node", "scripts/qa/run-matrix.mjs", "--backend", backend]
        if not args.backend_only:
            dist = ".next-qa-matrix-dev" if args.dev_smoke else ".next-qa-matrix"
            front_env = {
                **env,
                "NEXT_DIST_DIR": dist,
                "APP_BUILD_SHA": sha,
                "FMP_BACKEND_URL": backend,
                "BETTER_AUTH_URL": frontend,
                "BETTER_AUTH_SECRET": "gerarai-local-fixture-only-no-accounts-or-credentials",
            }
            if args.build:
                subprocess.run(
                    ["npm", "run", "prebuild"],
                    check=True,
                    cwd=ROOT,
                    env=front_env,
                    stdout=sys.stderr,
                )
                build_tree = effective_tree()
                subprocess.run(
                    [str(ROOT / "node_modules/.bin/next"), "build"],
                    check=True,
                    cwd=ROOT,
                    env=front_env,
                    stdout=sys.stderr,
                )
                if effective_tree() != build_tree:
                    raise SystemExit(
                        "Next alteró el árbol versionado durante el build local"
                    )
                base_env["GERARAI_QA_BUILD_TREE"] = build_tree
                standalone = ROOT / dist / "standalone"
                shutil.copytree(
                    ROOT / dist / "static",
                    standalone / dist / "static",
                    dirs_exist_ok=True,
                )
                shutil.copytree(
                    ROOT / "public", standalone / "public", dirs_exist_ok=True
                )
                command_front = ["node", str(standalone / "server.js")]
                front_env.update(HOSTNAME="127.0.0.1", PORT=str(front_port))
            else:
                next_cli = str(ROOT / "node_modules/.bin/next")
                command_front = [
                    next_cli,
                    "dev",
                    "--hostname",
                    "127.0.0.1",
                    "--port",
                    str(front_port),
                ]
            start(
                stack,
                command_front,
                cwd=ROOT,
                env=front_env,
                output=directory / "next.log",
                ready=frontend + "/api/health",
            )
            if args.caddy:
                proxy_front = f"http://127.0.0.1:{port()}"
                config = (ROOT / "infra/caddy/Caddyfile").read_text()
                config = config.replace(
                    "{$BACKEND_DOMAIN}", f"http://127.0.0.1:{port()}"
                )
                marker = secrets.token_hex(16)
                config = config.replace(
                    "{$FRONTEND_DOMAIN:gerarai.es} {",
                    f"{proxy_front} {{\n\theader X-Gerarai-QA-Proxy {marker}",
                )
                base_env["GERARAI_QA_PROXY_MARKER"] = marker
                config = config.replace(
                    "gerarai.duckdns.org {", f"http://127.0.0.1:{port()} {{"
                )
                config = config.replace(
                    "gerarai-frontend:3000", f"127.0.0.1:{front_port}"
                )
                config = config.replace("backend:8000", f"127.0.0.1:{backend_port}")
                caddyfile = directory / "Caddyfile"
                caddyfile.write_text("{\n\tadmin off\n\tauto_https off\n}\n" + config)
                start(
                    stack,
                    [
                        str(args.caddy.absolute()),
                        "run",
                        "--config",
                        str(caddyfile),
                        "--adapter",
                        "caddyfile",
                    ],
                    cwd=directory,
                    env=base_env,
                    output=directory / "caddy.log",
                    ready=proxy_front + "/api/health",
                )
                frontend = proxy_front
            command.extend(["--frontend", frontend, "--dist-dir", dist])
            if args.dev_smoke:
                command.append("--dev-smoke")
        if args.case_prefix:
            command.extend(["--case-prefix", args.case_prefix])
        return subprocess.run(command, cwd=ROOT, env=base_env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
