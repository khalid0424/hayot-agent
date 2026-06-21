"""HayotBot Excel reports — four professional workbooks.

    build_finance()  → Finance.xlsx
    build_trackers() → Trackers.xlsx
    build_prayer()   → Prayer.xlsx
    build_tasks()    → Tasks.xlsx
    build_all()      → [paths...]
"""
from . import finance, trackers, prayer, tasks


def build_finance(path=None):
    return finance.build(path)


def build_trackers(path=None):
    return trackers.build(path)


def build_prayer(path=None):
    return prayer.build(path)


def build_tasks(path=None):
    return tasks.build(path)


def build_all():
    """Build all four workbooks; returns a list of file paths."""
    return [build_finance(), build_trackers(), build_prayer(), build_tasks()]
