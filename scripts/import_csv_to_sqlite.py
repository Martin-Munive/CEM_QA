import argparse
import csv
import sqlite3
from pathlib import Path


TABLES = [
    "Sources",
    "Questions",
    "AnswerOptions",
    "QuestionSources",
    "Attempts",
    "ImportQuestionsRaw",
]


RENAMES = {
    "Sources": "sources",
    "Questions": "questions",
    "AnswerOptions": "answer_options",
    "QuestionSources": "question_sources",
    "Attempts": "attempts",
    "ImportQuestionsRaw": "import_questions_raw",
}

BOOLEAN_COLUMNS = {
    "answer_options": {"is_active"},
    "attempts": {"is_correct"},
}

STATUS_MAP = {
    "questions": {
        "review": "needs_review",
        "pending": "needs_review",
        "inactive": "retired",
        "enabled": "active",
    },
    "study_sessions": {
        "open": "active",
        "done": "completed",
    },
}


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def normalize_value(table: str, column: str, value: str | None) -> str | int | None:
    if value is None or value == "":
        return None
    if column in BOOLEAN_COLUMNS.get(table, set()):
        lowered = value.strip().lower()
        if lowered in {"true", "-1", "1", "yes", "si"}:
            return 1
        if lowered in {"false", "0", "no"}:
            return 0
    if column == "status" and table in STATUS_MAP:
        return STATUS_MAP[table].get(value.strip().lower(), value)
    return value


def insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, str]]) -> int:
    if not rows:
        return 0
    columns = list(rows[0].keys())
    placeholders = ", ".join(["?"] * len(columns))
    quoted_columns = ", ".join([f'"{column}"' for column in columns])
    sql = f'INSERT OR REPLACE INTO {table} ({quoted_columns}) VALUES ({placeholders})'
    values = [[normalize_value(table, column, row.get(column)) for column in columns] for row in rows]
    conn.executemany(sql, values)
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import CEM Q&A Access CSV exports into SQLite.")
    parser.add_argument("--csv-dir", required=True, type=Path)
    parser.add_argument("--sqlite-path", required=True, type=Path)
    parser.add_argument("--schema", required=True, type=Path)
    args = parser.parse_args()

    args.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(args.sqlite_path)
    conn.execute("PRAGMA foreign_keys = ON")

    with args.schema.open("r", encoding="utf-8") as fh:
        conn.executescript(fh.read())

    counts: dict[str, int] = {}
    with conn:
        for access_table in TABLES:
            rows = read_rows(args.csv_dir / f"{access_table}.csv")
            counts[RENAMES[access_table]] = insert_rows(conn, RENAMES[access_table], rows)

    for table, count in counts.items():
        print(f"{table}={count}")

    conn.close()


if __name__ == "__main__":
    main()
