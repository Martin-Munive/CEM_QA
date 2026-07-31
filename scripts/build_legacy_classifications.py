import argparse
import re
import sqlite3
from pathlib import Path


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_") or "unknown"


def get_axis_id(conn: sqlite3.Connection, axis_code: str) -> int:
    row = conn.execute(
        "SELECT axis_id FROM classification_axes WHERE axis_code = ?",
        (axis_code,),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"Missing classification axis: {axis_code}")
    return int(row[0])


def get_or_create_term(
    conn: sqlite3.Connection,
    axis_id: int,
    term_name: str,
    parent_term_id: int | None = None,
) -> int:
    term_code = slugify(term_name)
    row = conn.execute(
        "SELECT term_id FROM classification_terms WHERE axis_id = ? AND term_code = ?",
        (axis_id, term_code),
    ).fetchone()
    if row is not None:
        return int(row[0])

    cursor = conn.execute(
        """
        INSERT INTO classification_terms(axis_id, parent_term_id, term_code, term_name)
        VALUES (?, ?, ?, ?)
        """,
        (axis_id, parent_term_id, term_code, term_name.strip()),
    )
    return int(cursor.lastrowid)


def add_classification(
    conn: sqlite3.Connection,
    question_id: int,
    term_id: int,
    is_primary: int,
    rationale: str,
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO question_classifications(
            question_id, term_id, weight, is_primary, rationale, source
        )
        VALUES (?, ?, 1, ?, ?, 'legacy_access')
        """,
        (question_id, term_id, is_primary, rationale),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build initial multiaxis classifications from legacy CEM Q&A fields.")
    parser.add_argument("--sqlite-path", required=True, type=Path)
    args = parser.parse_args()

    conn = sqlite3.connect(args.sqlite_path)
    conn.execute("PRAGMA foreign_keys = ON")

    axes = {
        "topic": get_axis_id(conn, "topic"),
        "organ_system": get_axis_id(conn, "organ_system"),
        "question_format": get_axis_id(conn, "question_format"),
    }

    rows = conn.execute(
        """
        SELECT question_id, topic, subtopic, system_area, question_type
        FROM questions
        """
    ).fetchall()

    with conn:
        for question_id, topic, subtopic, system_area, question_type in rows:
            parent_topic_id = None
            if topic:
                parent_topic_id = get_or_create_term(conn, axes["topic"], topic)
                add_classification(conn, question_id, parent_topic_id, 1, "Legacy Access topic")

            if subtopic:
                subtopic_id = get_or_create_term(conn, axes["topic"], subtopic, parent_topic_id)
                add_classification(conn, question_id, subtopic_id, 0, "Legacy Access subtopic")

            if system_area:
                system_id = get_or_create_term(conn, axes["organ_system"], system_area)
                add_classification(conn, question_id, system_id, 1, "Legacy Access system_area")

            if question_type:
                format_id = get_or_create_term(conn, axes["question_format"], question_type)
                add_classification(conn, question_id, format_id, 1, "Legacy Access question_type")

    counts = conn.execute(
        """
        SELECT ca.axis_code, COUNT(qc.question_classification_id)
        FROM classification_axes ca
        LEFT JOIN classification_terms ct ON ct.axis_id = ca.axis_id
        LEFT JOIN question_classifications qc ON qc.term_id = ct.term_id
        GROUP BY ca.axis_code
        ORDER BY ca.axis_code
        """
    ).fetchall()

    for axis_code, count in counts:
        print(f"{axis_code}={count}")

    conn.close()


if __name__ == "__main__":
    main()
