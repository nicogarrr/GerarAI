#!/usr/bin/env python3
"""Panel de finanzas personales, solo lectura y sin servicios externos."""

import argparse
import csv
import io
import re
from datetime import date
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERIES = (
    ("ingresos", "Ingresos"),
    ("gastos", "Gastos"),
    ("aportaciones", "Aportaciones"),
)
MAX_BYTES = 2_000_000
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
AMOUNT = re.compile(r"([0-9]{1,9})(?:[.,]([0-9]{1,2}))?")
MONTHS = [
    "Ene",
    "Feb",
    "Mar",
    "Abr",
    "May",
    "Jun",
    "Jul",
    "Ago",
    "Sep",
    "Oct",
    "Nov",
    "Dic",
]
CSS = """
:root{color-scheme:dark;--ink:#f1f5f9;--muted:#a9b8ca;--bg:#101720;--card:#172230;
--edge:#344356;--income:#56dbb5;--expense:#ff9c83;--investment:#a9aeff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:65rem;margin:auto;padding:clamp(1rem,5vw,3rem)}
h1,h2,p{margin:0}h1{font-size:clamp(1.85rem,6vw,2.65rem);line-height:1.14;letter-spacing:-.035em}
h2{font-size:1.12rem}.muted,caption,dt{color:var(--muted)}
header p{margin:.4rem 0 0}.eyebrow{margin:0 0 .55rem;color:var(--income);font-size:.84rem;
font-weight:700;letter-spacing:.09em;text-transform:uppercase}
section{margin-top:1.15rem;background:var(--card);border:1px solid var(--edge);border-radius:.8rem;
padding:clamp(.9rem,3vw,1.4rem)}.totals{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));
gap:.6rem;margin:.8rem 0 0}.totals div,.plot{border-top:1px solid var(--edge);padding:.55rem 0}
dd{margin:0;font-size:clamp(1.05rem,3vw,1.55rem);font-weight:680;overflow-wrap:anywhere}
.legend{display:flex;flex-wrap:wrap;gap:.35rem 1.25rem;list-style:none;padding:0;margin:.6rem 0}
.legend li{display:flex;align-items:center;gap:.4rem;font-size:.9rem}
.ingresos{--series:var(--income)}.gastos{--series:var(--expense)}.aportaciones{--series:var(--investment)}
.dot,.bar{background:var(--series);border-radius:.2rem}.dot{width:.72rem;height:.72rem}
.plot{display:grid;grid-template-columns:5.3rem 1fr;align-items:center;gap:.35rem;font-size:.9rem}
.track{display:grid;gap:.18rem}.bar{height:.44rem}.scale{margin-bottom:.5rem;font-size:.87rem}
.table-wrap{overflow:auto;margin-top:.4rem}.table-wrap:focus-visible{outline:2px solid var(--income)}
table{border-collapse:collapse;width:100%;font-size:.94rem}caption{text-align:left;padding-bottom:.35rem}
th,td{padding:.42rem .35rem;border-bottom:1px solid var(--edge);white-space:nowrap;text-align:right}
th:first-child{text-align:left}footer{margin-top:1rem;font-size:.87rem}
@media(max-width:32rem){.totals{grid-template-columns:1fr}.totals div{display:flex;gap:.5rem;justify-content:space-between}
.plot{grid-template-columns:4.7rem 1fr}table{font-size:.8125rem}
th,td{padding-inline:.15rem}th{white-space:normal;overflow-wrap:anywhere}}
"""


class CsvError(ValueError):
    """An input is missing or invalid; do not render partial totals."""


def read_months(folder: Path, series: str) -> dict[str, int]:
    filename = f"{series}.csv"
    path = folder / filename
    # No links or special files: the three named CSVs are the only inputs.
    try:
        if path.is_symlink() or not path.is_file():
            raise CsvError(f"{filename}: falta un CSV regular en la carpeta de datos.")
        with path.open("rb") as file:
            raw = file.read(MAX_BYTES + 1)
    except OSError as exc:
        raise CsvError(f"{filename}: no se ha podido leer.") from exc
    if len(raw) > MAX_BYTES:
        raise CsvError(f"{filename}: supera el máximo de 2 MB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise CsvError(f"{filename}: el fichero no está en UTF-8.") from exc

    first_line = text.split("\n", 1)[0]
    delimiter = ";" if ";" in first_line else ","
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    totals: dict[str, int] = {}
    try:
        header = [name.strip().lower() for name in next(rows, [])]
        if (
            not {"fecha", "importe"} <= set(header)
            or len(set(header)) != len(header)
            or "" in header
        ):
            raise CsvError(
                f"{filename}: se necesitan columnas únicas con encabezados fecha e importe."
            )
        date_col, amount_col = header.index("fecha"), header.index("importe")
        for row in rows:
            if not row:
                continue
            line = rows.line_num
            if len(row) != len(header):
                raise CsvError(
                    f"{filename}, línea {line}: el número de columnas no coincide."
                )
            day = row[date_col].strip()
            try:
                if not ISO_DATE.fullmatch(day):
                    raise ValueError
                month = date.fromisoformat(day).isoformat()[:7]
            except ValueError as exc:
                raise CsvError(
                    f"{filename}, línea {line}: fecha no válida; usa AAAA-MM-DD."
                ) from exc
            amount = AMOUNT.fullmatch(row[amount_col].strip())
            if amount is None:
                raise CsvError(
                    f"{filename}, línea {line}: importe no válido; usa euros positivos o cero, sin separador de miles."
                )
            whole, fraction = amount.groups()
            cents = int(whole) * 100 + int((fraction or "").ljust(2, "0"))
            totals[month] = totals.get(month, 0) + cents
    except csv.Error as exc:
        raise CsvError(f"{filename}, línea {rows.line_num}: CSV mal formado.") from exc
    return totals


def euros(cents: int) -> str:
    whole, fraction = divmod(cents, 100)
    return f"{whole:,}".replace(",", ".") + f",{fraction:02d}\u00a0€"


def month_name(month: str) -> str:
    return f"{MONTHS[int(month[5:]) - 1]} {month[:4]}"


def dashboard(data: dict[str, dict[str, int]]) -> str:
    months = sorted({month for values in data.values() for month in values})
    if not months:
        return '<section><h2>Aún no hay movimientos</h2><p class="muted">Añade filas a los CSV y recarga esta página.</p></section>'

    def cell(key: str, month: str) -> str:
        return (
            euros(data[key][month])
            if month in data[key]
            else '<span aria-label="Sin registros">–</span>'
        )

    totals = "".join(
        f"<div><dt>{label}</dt><dd>{euros(sum(data[key].values())) if data[key] else 'Sin registros'}</dd></div>"
        for key, label in SERIES
    )
    legend = "".join(
        f'<li><span class="dot {key}"></span>{label}</li>' for key, label in SERIES
    )
    visible = months[-12:]
    peak = max(data[key].get(month, 0) for month in visible for key, _ in SERIES)
    plots = []
    for month in visible:
        bars = "".join(
            f'<span class="bar {key}" style="width:{100 * data[key].get(month, 0) / (peak or 1):.6f}%"></span>'
            for key, _ in SERIES
        )
        plots.append(
            f'<div class="plot"><span>{month_name(month)}</span><div class="track">{bars}</div></div>'
        )
    cols = "".join(f'<th scope="col">{label}</th>' for _, label in SERIES)
    details = "".join(
        f'<tr><th scope="row">{month_name(month)}</th>'
        + "".join(f"<td>{cell(key, month)}</td>" for key, _ in SERIES)
        + "</tr>"
        for month in reversed(months)
    )
    return f"""
        <section><h2>Totales de los CSV</h2><dl class="totals">{totals}</dl></section>
        <section>
          <h2>Evolución mensual</h2>
          <ul class="legend">{legend}</ul>
          <p class="muted scale">Últimos {len(visible)} meses con registros · Escala común: 0 a {euros(peak)}</p>
          <div aria-hidden="true">{"".join(plots)}</div>
        </section>
        <section><h2>Detalle por mes</h2>
          <div class="table-wrap" tabindex="0" role="region" aria-label="Tabla mensual">
            <table><caption>Importes en euros. Un guion indica que no hay registros.</caption>
              <thead><tr><th scope="col">Mes</th>{cols}</tr></thead><tbody>{details}</tbody>
            </table>
          </div>
        </section>"""


def page(body: str) -> bytes:
    return f"""<!doctype html><html lang="es"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Finanzas personales | GerarAI local</title><style>{CSS}</style>
    <main><header><p class="eyebrow">GerarAI · Solo local</p><h1>Finanzas personales</h1>
    <p class="muted">Consulta tus ingresos, gastos y aportaciones a partir de tus CSV.</p></header>
    {body}<footer class="muted">Solo lectura. No modifica tu cartera ni guarda los datos en GerarAI.</footer>
    </main></html>""".encode()


class PanelHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, folder: Path, **kwargs):
        self.folder = folder
        super().__init__(*args, **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        port = self.server.server_port
        if self.headers.get_all("Host") not in (
            [f"127.0.0.1:{port}"],
            [f"localhost:{port}"],
        ):
            self.send_error(403)
            return
        if self.path != "/":
            self.send_error(404)
            return
        try:
            data = {key: read_months(self.folder, key) for key, _ in SERIES}
            payload, status = page(dashboard(data)), 200
        except CsvError as exc:
            payload, status = (
                page(
                    f"<section><h2>Revisa los CSV</h2><p>{escape(str(exc))}</p>"
                    '<p class="muted">Corrige el fichero y recarga. No se muestran totales parciales.</p></section>'
                ),
                422,
            )
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
        )
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--datos",
        type=Path,
        required=True,
        help="Carpeta privada fuera del repositorio",
    )
    parser.add_argument("--puerto", type=int, default=8765)
    args = parser.parse_args()
    folder = args.datos.expanduser().resolve()
    if not folder.is_dir() or folder.is_relative_to(
        Path(__file__).resolve().parents[1]
    ):
        parser.error("--datos debe ser una carpeta existente fuera del repositorio")
    if not 1024 <= args.puerto <= 65535:
        parser.error("--puerto debe estar entre 1024 y 65535")
    try:
        with ThreadingHTTPServer(
            ("127.0.0.1", args.puerto), partial(PanelHandler, folder=folder)
        ) as server:
            print(
                f"Panel local: http://127.0.0.1:{args.puerto} (Ctrl+C para salir)",
                flush=True,
            )
            server.serve_forever()
    except OSError as exc:
        parser.exit(
            1, f"No se pudo abrir el panel en el puerto {args.puerto}: {exc.strerror}\n"
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
