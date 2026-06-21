"""Read/write access to the Obsidian vault (markdown notes)."""
import datetime as dt
from pathlib import Path

import config

VAULT = config.VAULT_PATH


def _safe(relpath):
    p = (VAULT / relpath).resolve()
    if VAULT not in p.parents and p != VAULT:
        raise ValueError("Роҳ берун аз vault аст")
    return p


def ensure_vault():
    VAULT.mkdir(parents=True, exist_ok=True)


def list_files(subdir=""):
    base = _safe(subdir) if subdir else VAULT
    if not base.exists():
        return []
    out = []
    for p in sorted(base.rglob("*.md")):
        out.append(str(p.relative_to(VAULT)))
    return out


def list_folders():
    if not VAULT.exists():
        return []
    folders = set()
    for p in VAULT.rglob("*.md"):
        rel = p.relative_to(VAULT)
        if rel.parent != Path("."):
            folders.add(str(rel.parent))
    return sorted(folders)


def read_file(relpath, max_chars=3500):
    p = _safe(relpath)
    if not p.exists():
        return None
    txt = p.read_text(encoding="utf-8", errors="ignore")
    if len(txt) > max_chars:
        txt = txt[:max_chars] + "\n…(буриш)"
    return txt


def search(query, limit=15):
    """Return list of (relpath, line) matching query (case-insensitive)."""
    q = query.lower()
    hits = []
    if not VAULT.exists():
        return hits
    for p in VAULT.rglob("*.md"):
        try:
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if q in line.lower():
                    hits.append((str(p.relative_to(VAULT)), i, line.strip()[:120]))
                    if len(hits) >= limit:
                        return hits
        except Exception:
            continue
    return hits


def daily_note_path():
    ensure_vault()
    folder = VAULT / "Рӯзнома"
    folder.mkdir(exist_ok=True)
    today = dt.datetime.now(config.TZ).strftime("%Y-%m-%d")
    return folder / f"{today}.md"


def append_daily(text):
    p = daily_note_path()
    stamp = dt.datetime.now(config.TZ).strftime("%H:%M")
    header = "" if p.exists() else f"# {p.stem}\n\n"
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{header}- {stamp} — {text}\n")
    return str(p.relative_to(VAULT))


def write_plan(title, content):
    ensure_vault()
    folder = VAULT / "Нақшаҳо"
    folder.mkdir(exist_ok=True)
    safe_title = "".join(ch for ch in title if ch not in '\\/:*?"<>|').strip()[:60] or "naqsha"
    p = folder / f"{safe_title}.md"
    p.write_text(content, encoding="utf-8")
    return str(p.relative_to(VAULT))


def vault_overview():
    files = list_files()
    return f"Vault: {len(files)} файл.\n" + "\n".join("- " + f for f in files[:40])
