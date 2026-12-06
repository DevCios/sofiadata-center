"""CSV and printable HTML output (ADR-0010).

CSV: UTF-8 with BOM (Excel), and cells that a spreadsheet would read as a
formula are prefixed with an apostrophe. HTML: every value escaped, no
JavaScript, inline CSS with a print layout.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from zoneinfo import ZoneInfo

from rmm_core.modules.reporting.generators import Cell, ReportData

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Header:
    tenant_name: str
    scope_label: str
    period_label: str | None
    generated_at: datetime
    tz: ZoneInfo


def _local(value: datetime, tz: ZoneInfo) -> str:
    aware = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return aware.astimezone(tz).strftime("%Y-%m-%d %H:%M")


def cell_text(value: Cell, tz: ZoneInfo) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, datetime):
        return _local(value, tz)
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def safe_csv_cell(text: str) -> str:
    """Neutralise spreadsheet formula injection (CSV injection)."""
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def render_csv(data: ReportData, header: Header) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([safe_csv_cell(c) for c in data.columns])
    for row in data.rows:
        writer.writerow([safe_csv_cell(cell_text(v, header.tz)) for v in row])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


_CSS = """
body{font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#0f172a;margin:32px;font-size:13px}
h1{font-size:20px;margin:0 0 4px}
.meta{color:#475569;margin:0 0 16px}
.summary{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px;padding:0;list-style:none}
.summary li{border:1px solid #e2e8f0;border-radius:8px;padding:8px 12px}
.summary b{display:block;font-size:16px}
table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid #e2e8f0;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f8fafc;font-size:11px;text-transform:uppercase;color:#475569}
.notes{color:#475569;font-size:12px;margin-top:16px}
@media print{body{margin:12mm}th{background:#eee}tr{page-break-inside:avoid}}
""".strip()


def render_html(data: ReportData, header: Header) -> bytes:
    meta = [header.tenant_name, header.scope_label]
    if header.period_label:
        meta.append(header.period_label)
    meta.append(f"Generado: {_local(header.generated_at, header.tz)} ({header.tz.key})")
    summary = "".join(f"<li>{escape(k)}<b>{escape(v)}</b></li>" for k, v in data.summary)
    head = "".join(f"<th>{escape(c)}</th>" for c in data.columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(cell_text(v, header.tz))}</td>" for v in row) + "</tr>" for row in data.rows
    ) or f'<tr><td colspan="{len(data.columns)}">Sin registros en el alcance del reporte.</td></tr>'
    notes = "".join(f"<p>{escape(n)}</p>" for n in data.notes)
    html = (
        '<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">'
        f"<title>{escape(data.title)}</title><style>{_CSS}</style></head><body>"
        f"<h1>{escape(data.title)}</h1><p class=\"meta\">{escape(' · '.join(meta))}</p>"
        f'<ul class="summary">{summary}</ul>'
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        f'<div class="notes">{notes}</div></body></html>'
    )
    return html.encode("utf-8")
