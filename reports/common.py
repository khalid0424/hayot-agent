"""Shared styling & helpers for the HayotBot Excel workbooks.

Every workbook (Finance / Trackers / Prayer / Tasks) uses these helpers so the
look & feel stays consistent and "professional": structured tables, auto
filters, freeze panes, conditional formatting, data validation and charts.
"""
import datetime as dt

import config

MONTHS_TJ = ["", "Январ", "Феврал", "Март", "Апрел", "Май", "Июн",
             "Июл", "Август", "Сентябр", "Октябр", "Ноябр", "Декабр"]

MATRIX_DAYS = 180  # cap matrix history so workbooks stay light


def styles():
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    thin = Side(style="thin", color="D0D0D0")
    return {
        "hdr_font": Font(bold=True, color="FFFFFF", size=11),
        "hdr_fill": PatternFill("solid", fgColor="2E7D32"),
        "title": Font(bold=True, size=15, color="1B5E20"),
        "sub": Font(italic=True, size=10, color="666666"),
        "bold": Font(bold=True),
        "big": Font(bold=True, size=13),
        "center": Alignment(horizontal="center", vertical="center"),
        "left": Alignment(horizontal="left", vertical="center"),
        "border": Border(left=thin, right=thin, top=thin, bottom=thin),
        "green": PatternFill("solid", fgColor="C8E6C9"),
        "red": PatternFill("solid", fgColor="FFCDD2"),
        "yellow": PatternFill("solid", fgColor="FFF9C4"),
        "blue": PatternFill("solid", fgColor="BBDEFB"),
        "grey": PatternFill("solid", fgColor="ECEFF1"),
        "PatternFill": PatternFill,
        "Font": Font,
        "Alignment": Alignment,
    }


def header_row(ws, row, labels, st, start_col=1):
    for j, label in enumerate(labels, start=start_col):
        c = ws.cell(row=row, column=j, value=label)
        c.font = st["hdr_font"]
        c.fill = st["hdr_fill"]
        c.alignment = st["center"]
        c.border = st["border"]


def widths(ws, ws_widths, start_col=1):
    from openpyxl.utils import get_column_letter
    for i, w in enumerate(ws_widths, start=start_col):
        ws.column_dimensions[get_column_letter(i)].width = w


def money_fmt(cell):
    cell.number_format = "#,##0"


def pct_fmt(cell):
    cell.number_format = "0\"%\""


def add_table(ws, ref, name, style="TableStyleMedium2"):
    """Wrap a header+data range in a real Excel structured Table (with filter)."""
    from openpyxl.worksheet.table import Table, TableStyleInfo
    try:
        tbl = Table(displayName=name, ref=ref)
        tbl.tableStyleInfo = TableStyleInfo(
            name=style, showFirstColumn=False, showLastColumn=False,
            showRowStripes=True, showColumnStripes=False)
        ws.add_table(tbl)
    except Exception:
        # Tables require ≥1 data row and unique names; fall back to auto-filter
        ws.auto_filter.ref = ref


def dropdown(ws, cell_range, choices):
    """Attach a list data-validation (dropdown) to a range."""
    from openpyxl.worksheet.datavalidation import DataValidation
    dv = DataValidation(type="list", formula1='"%s"' % ",".join(choices),
                        allow_blank=True)
    dv.error = "Қиймати нодуруст"
    dv.prompt = "Аз рӯйхат интихоб кунед"
    ws.add_data_validation(dv)
    dv.add(cell_range)


def cf_equal(ws, rng, text, fill):
    from openpyxl.formatting.rule import CellIsRule
    ws.conditional_formatting.add(
        rng, CellIsRule(operator="equal", formula=['"%s"' % text], fill=fill))


def cf_scale(ws, rng):
    """Green→yellow→red colour scale (used for % columns / heatmaps)."""
    from openpyxl.formatting.rule import ColorScaleRule
    ws.conditional_formatting.add(rng, ColorScaleRule(
        start_type="num", start_value=0, start_color="FFCDD2",
        mid_type="num", mid_value=50, mid_color="FFF9C4",
        end_type="num", end_value=100, end_color="C8E6C9"))


def date_range(first_iso, days_cap=MATRIX_DAYS):
    today = config.today()
    start = today - dt.timedelta(days=days_cap - 1)
    if first_iso:
        try:
            f = dt.date.fromisoformat(first_iso[:10])
            if f > start:
                start = f
        except ValueError:
            pass
    out, d = [], start
    while d <= today:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def default_path(stem):
    stamp = dt.datetime.now(config.TZ).strftime("%Y%m%d_%H%M")
    return config.EXPORT_DIR / f"{stem}_{stamp}.xlsx"


def title_block(ws, title, subtitle, st, tab_color):
    ws.sheet_properties.tabColor = tab_color
    ws["A1"] = title
    ws["A1"].font = st["title"]
    if subtitle:
        ws["A2"] = subtitle
        ws["A2"].font = st["sub"]
