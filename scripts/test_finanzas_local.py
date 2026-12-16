import http.client
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from functools import partial
from pathlib import Path

from finanzas_local import (
    MAX_BYTES,
    CsvError,
    PanelHandler,
    ThreadingHTTPServer,
    dashboard,
    euros,
    read_months,
)

HEADER = "fecha;importe\n"


class LocalFinancesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        for series in ("gastos", "ingresos", "aportaciones"):
            self.write(series, HEADER)

    def write(self, series, text):
        (self.folder / f"{series}.csv").write_text(text, encoding="utf-8")

    def test_bom_extra_column_quoted_comma_leap_day_and_exact_cents(self):
        self.write(
            "gastos",
            '\ufefffecha,importe,concepto\r\n2024-02-29,"0,10","comida, café"\r\n2024-02-01,0.20,otro\r\n',
        )
        self.assertEqual(read_months(self.folder, "gastos"), {"2024-02": 30})
        self.assertEqual(euros(120030), "1.200,30\u00a0€")

    def test_rejects_invalid_dates_amounts_and_malformed_rows(self):
        for row in (
            "2026-02-29;1",
            "20260101;1",
            "2026-01-01;1.000",
            "2026-01-01;-1",
            "2026-01-01;1e2",
            "2026-01-01;NaN",
            "2026-01-01;1;extra",
            '2026-01-01;"3',
        ):
            with self.subTest(row=row):
                self.write("gastos", HEADER + row)
                with self.assertRaisesRegex(CsvError, "gastos.csv, línea 2"):
                    read_months(self.folder, "gastos")

    def test_bad_headers_encoding_and_size(self):
        for contents, message in (
            ("Fecha;fecha;importe\n", "encabezados"),
            ("saldo;importe\n", "encabezados"),
            (b"\x80", "UTF-8"),
            (b"x" * (MAX_BYTES + 1), "2 MB"),
        ):
            path = self.folder / "gastos.csv"
            path.write_bytes(
                contents.encode() if isinstance(contents, str) else contents
            )
            with self.assertRaisesRegex(CsvError, message):
                read_months(self.folder, "gastos")

    @unittest.skipUnless(os.name == "posix", "special file availability")
    def test_does_not_follow_symlinks_or_read_fifos(self):
        path = self.folder / "gastos.csv"
        path.unlink()
        path.symlink_to(self.folder / "ingresos.csv")
        with self.assertRaisesRegex(CsvError, "CSV regular"):
            read_months(self.folder, "gastos")
        path.unlink()
        os.mkfifo(path)
        with self.assertRaisesRegex(CsvError, "CSV regular"):
            read_months(self.folder, "gastos")

    def test_nonexistent_or_in_repo_directory_stops_cli(self):
        command = [
            sys.executable,
            str(Path(__file__).with_name("finanzas_local.py")),
            "--datos",
        ]
        for path in (self.folder / "no-existe", Path(__file__).resolve().parent):
            with self.subTest(path=path):
                result = subprocess.run(
                    [*command, str(path)],
                    text=True,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("carpeta existente fuera del repositorio", result.stderr)

    def test_chart_caps_12_months_but_retains_all_rows_in_table(self):
        months = {f"2025-{month:02d}": 100 for month in range(1, 13)}
        html = dashboard(
            {"ingresos": months | {"2026-01": 0}, "gastos": {}, "aportaciones": {}}
        )
        chart, table = html.split("Detalle por mes")
        self.assertIn("Últimos 12 meses", chart)
        self.assertNotIn("Ene 2025", chart)
        self.assertIn("Ene 2025", table)
        self.assertIn("0,00\u00a0€", table)
        self.assertIn('aria-label="Sin registros"', table)
        self.assertIn("12,00\u00a0€", chart)

    def test_http_privacy_read_only_reload_and_no_partial_totals(self):
        with ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(PanelHandler, folder=self.folder)
        ) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:

                def get(path="/", headers=None):
                    conn = http.client.HTTPConnection(
                        "127.0.0.1", server.server_port, timeout=5
                    )
                    try:
                        conn.request("GET", path, headers=headers or {})
                        response = conn.getresponse()
                        return (
                            response.status,
                            dict(response.getheaders()),
                            response.read().decode(),
                        )
                    finally:
                        conn.close()

                self.assertEqual(server.server_address[0], "127.0.0.1")
                self.assertIn("Aún no hay movimientos", get()[2])
                self.write("ingresos", HEADER + "2026-09-01;2350,50\n")
                self.write("gastos", HEADER + "2026-09-04;56,70\n2026-09-24;8,90\n")
                self.write("aportaciones", HEADER + "2026-09-08;350\n")
                status, headers, html = get()
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertIn(
                    "frame-ancestors 'none'", headers["Content-Security-Policy"]
                )
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
                for value in ("2.350,50", "65,60", "350,00"):
                    self.assertIn(value, html)
                self.assertEqual(get("/gastos.csv")[0], 404)
                self.assertEqual(get(headers={"Host": "invalid.local"})[0], 403)
                self.assertEqual(
                    (self.folder / "gastos.csv").read_text(),
                    HEADER + "2026-09-04;56,70\n2026-09-24;8,90\n",
                )
                (self.folder / "ingresos.csv").unlink()
                status, _, html = get()
                self.assertEqual(status, 422)
                self.assertIn("ingresos.csv", html)
                self.assertNotIn("65,60", html)
                self.assertNotIn(str(self.folder), html)
            finally:
                server.shutdown()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
