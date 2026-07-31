import argparse
import sqlite3
from pathlib import Path


TABLES = [
    "questions",
    "answer_options",
    "sources",
    "question_sources",
    "attempts",
    "import_questions_raw",
    "classification_axes",
    "classification_terms",
    "question_classifications",
]


def scalar(conn: sqlite3.Connection, sql: str) -> int:
    return int(conn.execute(sql).fetchone()[0])


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a CEM Q&A SQLite database.")
    parser.add_argument("--sqlite-path", required=True, type=Path)
    args = parser.parse_args()

    conn = sqlite3.connect(args.sqlite_path)
    conn.execute("PRAGMA foreign_keys = ON")

    for table in TABLES:
        print(f"{table}={scalar(conn, f'SELECT COUNT(*) FROM {table}')}")

    print(f"question_status={conn.execute('SELECT status, COUNT(*) FROM questions GROUP BY status').fetchall()}")
    print(f"option_kinds={conn.execute('SELECT option_kind, COUNT(*) FROM answer_options GROUP BY option_kind').fetchall()}")
    print(
        "options_per_question="
        f"{conn.execute('SELECT MIN(c), MAX(c) FROM (SELECT COUNT(*) c FROM answer_options GROUP BY question_id)').fetchone()}"
    )
    print(
        "missing_options="
        f"{scalar(conn, 'SELECT COUNT(*) FROM questions q WHERE NOT EXISTS (SELECT 1 FROM answer_options ao WHERE ao.question_id = q.question_id)')}"
    )
    print(
        "missing_classifications="
        f"{scalar(conn, 'SELECT COUNT(*) FROM questions q WHERE NOT EXISTS (SELECT 1 FROM question_classifications qc WHERE qc.question_id = q.question_id)')}"
    )

    conn.close()


if __name__ == "__main__":
    main()
