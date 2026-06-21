"""Backward-compatible Excel entry point.

The reporting code now lives in the modular `reports/` package, which produces
four professional workbooks (Finance / Trackers / Prayer / Tasks). This shim
keeps the old `excel_report.build()` call working (used by selftest and any
older callers) by delegating to the Finance workbook, and exposes `build_all()`.
"""
import reports


def build(path=None):
    """Compat: build the Finance workbook and return its path."""
    return reports.build_finance(path)


def build_all():
    """Build all four workbooks; returns a list of paths."""
    return reports.build_all()


def build_finance(path=None):
    return reports.build_finance(path)


def build_trackers(path=None):
    return reports.build_trackers(path)


def build_prayer(path=None):
    return reports.build_prayer(path)


def build_tasks(path=None):
    return reports.build_tasks(path)
