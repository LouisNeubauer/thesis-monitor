"""One-off: rename the old status names in data that was stored before the rename.

    BROKEN -> INVALIDATED      WEAKENING -> TO_REVIEW      INTACT -> ON_TRACK

Run it once after pulling the rename, from the repo root:

    .venv/bin/python -m scripts.migrate_terms

It rewrites the SQLite database (config.DB_PATH) and, if you have them, the private
label files in data/private/eval/. Each file it changes is first copied to a backup
next to it, named with the time of the run. Only files that still hold an old name
are touched, so running it twice is safe.
Filing text and quotes are never changed.
"""
import csv
import re
import shutil
from contextlib import closing
from datetime import datetime
from pathlib import Path

from eval.dataset import EVAL_DIR
from thesis_monitor import config, db

STAMP = datetime.now().strftime("%Y%m%dT%H%M%S")  # in every backup name, so a later run never overwrites one

# The only place the old names still appear in the code.
NEW = {"BROKEN": "INVALIDATED", "WEAKENING": "TO_REVIEW", "INTACT": "ON_TRACK",
       "missed_break": "missed_invalidation", "minority_broken": "minority_invalidated"}
OLD = re.compile(r"\b(" + "|".join(NEW) + r")\b")

# Columns that hold a status or text written by a model. Never a quote from a filing.
DB_COLUMNS = {
    "assessments": ["verdict_raw", "verdict_final", "rationale", "missing_information", "tool_trace"],
    "status_history": ["old_status", "new_status"],
    "alerts": ["old_status", "new_status", "reason"],
    "failures": ["category", "detail"],
}
CSV_COLUMNS = {"label", "jury_label", "votes", "status", "queue", "verdict", "rationale",
               "human", "agent", "human_status", "agent_status"}


def rename(text):
    return OLD.sub(lambda m: NEW[m.group(1)], text) if isinstance(text, str) else text


def migrate_db(conn) -> int:
    """Rename the old names in every listed column. Returns how many values changed."""
    changed = 0
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, columns in DB_COLUMNS.items():
        if table not in tables:
            continue
        for column in columns:
            for rowid, value in conn.execute(f"SELECT rowid, {column} FROM {table}").fetchall():
                new = rename(value)
                if new != value:
                    conn.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (new, rowid))
                    changed += 1
    if "alerts" in tables:
        for rowid, line in conn.execute("SELECT rowid, card_line FROM alerts").fetchall():
            # A card line reads 'P2 BROKEN (was INTACT). 10-Q filed ...: "<quote>" ...'. Rename
            # only the part before the quote starts, so the filing's words stay as filed.
            head, mark, quote = (line or "").partition('"')
            new = rename(head) + mark + quote
            if line and new != line:
                conn.execute("UPDATE alerts SET card_line = ? WHERE rowid = ?", (new, rowid))
                changed += 1
    conn.commit()
    return changed


def migrate_csv(path: Path) -> int:
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        header, rows = reader.fieldnames or [], list(reader)
    changed = 0
    for row in rows:
        for column in CSV_COLUMNS & set(header):
            new = rename(row[column])
            changed += new != row[column]
            row[column] = new
    if changed:
        shutil.copy2(path, path.with_name(f"{path.name}.{STAMP}.bak"))
        with path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=header)
            writer.writeheader()
            writer.writerows(rows)
    return changed


def main() -> None:
    db_path = Path(config.DB_PATH)
    if db_path.exists():
        backup = db_path.with_name(f"{db_path.stem}.before-rename-{STAMP}.db")
        shutil.copy2(db_path, backup)
        with closing(db.connect()) as conn:
            changed = migrate_db(conn)
        if changed:
            print(f"{db_path}: {changed} values renamed (backup: {backup.name})")
        else:
            backup.unlink()  # nothing changed, so the copy is not needed
            print(f"{db_path}: nothing to rename")
    for path in sorted(EVAL_DIR.rglob("*.csv")) if EVAL_DIR.exists() else []:
        n = migrate_csv(path)
        if n:
            print(f"{path.relative_to(EVAL_DIR)}: {n} values renamed (backup: {path.name}.{STAMP}.bak)")
    guide = EVAL_DIR / "labeling_guide.md"
    if guide.exists() and OLD.search(guide.read_text()):
        shutil.copy2(guide, guide.with_name(f"{guide.name}.{STAMP}.bak"))
        guide.write_text(rename(guide.read_text()))
        print("labeling_guide.md: renamed")


if __name__ == "__main__":
    main()
