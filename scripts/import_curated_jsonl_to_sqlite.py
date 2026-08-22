import argparse
import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any


SOURCE_SYSTEM = "cemqa_curated_jsonl"
ROLLBACK_SOURCE_SYSTEM = "cemqa_curated_jsonl_rollback"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Linea {line_no}: JSON invalido: {exc.msg}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"Linea {line_no}: el registro debe ser un objeto JSON.")
            records.append(record)
    if not records:
        raise ValueError("El JSONL no contiene registros.")
    return records


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def validate_records(records: list[dict[str, Any]]) -> str:
    issues: list[str] = []
    seen_uids: set[str] = set()
    batch_ids: set[str] = set()

    for index, record in enumerate(records, start=1):
        prefix = f"Registro {index}"
        uid = _text(record.get("question_uid"))
        if not uid:
            issues.append(f"{prefix}: falta question_uid.")
        elif uid in seen_uids:
            issues.append(f"{prefix}: question_uid duplicado ({uid}).")
        seen_uids.add(uid)

        if record.get("status") != "ready_for_import":
            issues.append(f"{prefix}: status debe ser ready_for_import.")
        if record.get("dataset_scope") != "private":
            issues.append(f"{prefix}: dataset_scope debe ser private.")

        batch_id = _text((record.get("batch") or {}).get("batch_id"))
        if not batch_id:
            issues.append(f"{prefix}: falta batch.batch_id.")
        else:
            batch_ids.add(batch_id)

        question = record.get("question") or {}
        for field in ("stem", "difficulty", "question_type", "high_yield_concept"):
            if not _text(question.get(field)):
                issues.append(f"{prefix}: falta question.{field}.")
        if not _text((record.get("explanation") or {}).get("rationale")):
            issues.append(f"{prefix}: falta explanation.rationale.")

        options = record.get("options") or {}
        correct = options.get("correct") or []
        distractors = options.get("distractors") or []
        if len(correct) != 4 or any(not _text(item) for item in correct):
            issues.append(f"{prefix}: se requieren 4 opciones correctas no vacias.")
        if len(distractors) != 11 or any(not _text(item) for item in distractors):
            issues.append(f"{prefix}: se requieren 11 distractores no vacios.")
        normalized_options = [_text(item).casefold() for item in [*correct, *distractors]]
        if len(normalized_options) != len(set(normalized_options)):
            issues.append(f"{prefix}: hay opciones duplicadas.")

        classifications = record.get("classifications") or []
        if not classifications:
            issues.append(f"{prefix}: falta clasificacion multieje.")
        classification_keys: set[tuple[str, str]] = set()
        for classification in classifications:
            axis_code = _text(classification.get("axis_code"))
            term_code = _text(classification.get("term_code"))
            term_name = _text(classification.get("term_name"))
            if not axis_code or not term_code or not term_name:
                issues.append(f"{prefix}: clasificacion incompleta.")
                continue
            key = (axis_code, term_code)
            if key in classification_keys:
                issues.append(f"{prefix}: clasificacion duplicada {axis_code}/{term_code}.")
            classification_keys.add(key)

        evidence = record.get("evidence") or []
        if not evidence:
            issues.append(f"{prefix}: falta evidencia.")
        for source in evidence:
            if not _text(source.get("title")) or not _text(source.get("source_type")):
                issues.append(f"{prefix}: evidencia sin title o source_type.")

    if len(batch_ids) != 1:
        issues.append("Todos los registros deben pertenecer a un unico batch_id.")
    if issues:
        preview = "\n".join(f"- {issue}" for issue in issues[:30])
        suffix = f"\n- ... {len(issues) - 30} incidencias adicionales" if len(issues) > 30 else ""
        raise ValueError(f"El lote no es importable:\n{preview}{suffix}")
    return next(iter(batch_ids))


def _classification(record: dict[str, Any], axis_code: str) -> dict[str, Any] | None:
    matches = [item for item in record["classifications"] if item.get("axis_code") == axis_code]
    if not matches:
        return None
    return next((item for item in matches if item.get("is_primary")), matches[0])


def _teaching_point(record: dict[str, Any]) -> str:
    question = record["question"]
    parts = [f"Concepto clave: {_text(question.get('high_yield_concept'))}"]
    conduct = _text(question.get("clinical_conduct"))
    if conduct:
        parts.append(f"Conducta clinica: {conduct}")
    return "\n\n".join(parts)


def _source_code(source: dict[str, Any]) -> str:
    identity = {
        key: source.get(key)
        for key in ("organization", "source_type", "title", "url", "year")
    }
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"CEMQA-SRC-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]}"


def _source_note(source: dict[str, Any]) -> str:
    details = {
        key: source.get(key)
        for key in ("organization", "url", "year", "note")
        if source.get(key) not in (None, "")
    }
    return json.dumps(details, ensure_ascii=False, sort_keys=True)


def create_backup(conn: sqlite3.Connection, backup_path: Path) -> Path:
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    if backup_path.exists():
        raise FileExistsError(f"El respaldo ya existe: {backup_path}")
    backup = sqlite3.connect(backup_path)
    try:
        conn.backup(backup)
    finally:
        backup.close()
    return backup_path


def default_backup_path(sqlite_path: Path, operation: str) -> Path:
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return sqlite_path.parent / "backups" / f"{sqlite_path.stem}.before-{operation}-{timestamp}.sqlite"


def _ensure_schema(conn: sqlite3.Connection) -> None:
    required = {
        "questions",
        "answer_options",
        "sources",
        "question_sources",
        "classification_axes",
        "classification_terms",
        "question_classifications",
        "attempts",
        "import_batches",
    }
    present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    missing = required - present
    if missing:
        raise ValueError(f"SQLite sin esquema CEM-QA completo: {sorted(missing)}")


def _attempt_count(conn: sqlite3.Connection, question_ids: list[int]) -> int:
    if not question_ids:
        return 0
    placeholders = ",".join("?" for _ in question_ids)
    return int(
        conn.execute(
            f"SELECT COUNT(*) FROM attempts WHERE question_id IN ({placeholders})",
            question_ids,
        ).fetchone()[0]
    )


def _existing_questions(conn: sqlite3.Connection, records: list[dict[str, Any]]) -> dict[str, tuple[int, str | None]]:
    uids = [record["question_uid"] for record in records]
    placeholders = ",".join("?" for _ in uids)
    rows = conn.execute(
        f"SELECT question_uid, question_id, source_batch FROM questions WHERE question_uid IN ({placeholders})",
        uids,
    )
    return {row[0]: (int(row[1]), row[2]) for row in rows}


def _upsert_axis_and_term(conn: sqlite3.Connection, classification: dict[str, Any]) -> int:
    axis_code = classification["axis_code"]
    conn.execute(
        "INSERT OR IGNORE INTO classification_axes(axis_code, axis_name) VALUES (?, ?)",
        (axis_code, axis_code.replace("_", " ").title()),
    )
    axis_id = int(
        conn.execute("SELECT axis_id FROM classification_axes WHERE axis_code = ?", (axis_code,)).fetchone()[0]
    )
    conn.execute(
        """
        INSERT INTO classification_terms(axis_id, term_code, term_name, is_active)
        VALUES (?, ?, ?, 1)
        ON CONFLICT(axis_id, term_code) DO UPDATE SET
            term_name = excluded.term_name,
            is_active = 1
        """,
        (axis_id, classification["term_code"], classification["term_name"]),
    )
    return int(
        conn.execute(
            "SELECT term_id FROM classification_terms WHERE axis_id = ? AND term_code = ?",
            (axis_id, classification["term_code"]),
        ).fetchone()[0]
    )


def _write_record(conn: sqlite3.Connection, record: dict[str, Any], batch_id: str) -> bool:
    topic_class = _classification(record, "topic")
    organ_class = _classification(record, "organ_system")
    question = record["question"]
    existed = conn.execute(
        "SELECT 1 FROM questions WHERE question_uid = ?", (record["question_uid"],)
    ).fetchone() is not None
    conn.execute(
        """
        INSERT INTO questions(
            question_uid, topic, subtopic, system_area, difficulty, question_type,
            stem, explanation, teaching_point, source_batch, source_rotation_id,
            status, dataset_scope
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 'private')
        ON CONFLICT(question_uid) DO UPDATE SET
            topic = excluded.topic,
            subtopic = excluded.subtopic,
            system_area = excluded.system_area,
            difficulty = excluded.difficulty,
            question_type = excluded.question_type,
            stem = excluded.stem,
            explanation = excluded.explanation,
            teaching_point = excluded.teaching_point,
            source_batch = excluded.source_batch,
            source_rotation_id = excluded.source_rotation_id,
            status = 'active',
            dataset_scope = 'private',
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            record["question_uid"],
            topic_class["term_name"] if topic_class else "Sin tema",
            topic_class["term_code"] if topic_class else None,
            organ_class["term_name"] if organ_class else None,
            question["difficulty"],
            question["question_type"],
            question["stem"],
            record["explanation"]["rationale"],
            _teaching_point(record),
            batch_id,
            str((record.get("source_exam") or {}).get("source_question_no") or ""),
        ),
    )
    question_id = int(
        conn.execute("SELECT question_id FROM questions WHERE question_uid = ?", (record["question_uid"],)).fetchone()[0]
    )
    conn.execute("DELETE FROM answer_options WHERE question_id = ?", (question_id,))
    conn.execute("DELETE FROM question_classifications WHERE question_id = ?", (question_id,))
    conn.execute("DELETE FROM question_sources WHERE question_id = ?", (question_id,))

    options = record["options"]
    for kind, values in (("correct", options["correct"]), ("distractor", options["distractors"])):
        conn.executemany(
            """
            INSERT INTO answer_options(
                question_id, option_text, option_kind, option_variant_no, is_active, quality_status
            ) VALUES (?, ?, ?, ?, 1, 'functional')
            """,
            [(question_id, text, kind, index) for index, text in enumerate(values, start=1)],
        )

    for classification in record["classifications"]:
        term_id = _upsert_axis_and_term(conn, classification)
        conn.execute(
            """
            INSERT INTO question_classifications(
                question_id, term_id, weight, is_primary, rationale, source
            ) VALUES (?, ?, ?, ?, ?, 'manual')
            """,
            (
                question_id,
                term_id,
                float(classification.get("weight") or 1),
                int(bool(classification.get("is_primary"))),
                classification.get("rationale"),
            ),
        )

    for source in record["evidence"]:
        source_code = _source_code(source)
        conn.execute(
            """
            INSERT INTO sources(source_code, source_title, source_type, source_note)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(source_code) DO UPDATE SET
                source_title = excluded.source_title,
                source_type = excluded.source_type,
                source_note = excluded.source_note
            """,
            (source_code, source["title"], source["source_type"], _source_note(source)),
        )
        source_id = int(conn.execute("SELECT source_id FROM sources WHERE source_code = ?", (source_code,)).fetchone()[0])
        conn.execute(
            "INSERT INTO question_sources(question_id, source_id, citation_note) VALUES (?, ?, ?)",
            (question_id, source_id, source.get("note")),
        )
    return existed


def import_jsonl(
    jsonl_path: Path,
    sqlite_path: Path,
    *,
    dry_run: bool = False,
    backup_path: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    records = read_jsonl(jsonl_path)
    batch_id = validate_records(records)
    source_hash = sha256_file(jsonl_path)
    conn = sqlite3.connect(sqlite_path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        _ensure_schema(conn)
        duplicate = conn.execute(
            """
            SELECT import_batch_id FROM import_batches
            WHERE source_system = ? AND source_hash = ? AND status = 'validated'
            ORDER BY import_batch_id DESC LIMIT 1
            """,
            (SOURCE_SYSTEM, source_hash),
        ).fetchone()
        if duplicate:
            return {
                "operation": "import",
                "status": "no_op",
                "reason": "source_hash_already_validated",
                "batch_id": batch_id,
                "records": len(records),
                "source_hash": source_hash,
                "import_batch_id": int(duplicate[0]),
                "backup_path": None,
            }

        existing = _existing_questions(conn, records)
        foreign_batches = sorted(
            uid for uid, (_, source_batch) in existing.items() if source_batch not in (None, batch_id)
        )
        if foreign_batches and not force:
            raise ValueError(
                "La importacion reemplazaria preguntas de otro lote; revise los UID: "
                + ", ".join(foreign_batches[:10])
            )
        attempts = _attempt_count(conn, [item[0] for item in existing.values()])
        if attempts and not force:
            raise ValueError(
                f"La importacion modificaria {attempts} intentos historicos. Use una migracion explicita, no --force."
            )

        actual_backup: Path | None = None
        if not dry_run:
            actual_backup = backup_path or default_backup_path(sqlite_path, f"import-{batch_id}")
            create_backup(conn, actual_backup)

        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                """
                INSERT INTO import_batches(source_system, source_path, source_hash, row_count, status)
                VALUES (?, ?, ?, ?, 'started')
                """,
                (SOURCE_SYSTEM, str(jsonl_path), source_hash, len(records)),
            )
            import_batch_id = int(cursor.lastrowid)
            updated = sum(_write_record(conn, record, batch_id) for record in records)
            conn.execute(
                "UPDATE import_batches SET status = 'validated' WHERE import_batch_id = ?",
                (import_batch_id,),
            )
            if dry_run:
                conn.execute("ROLLBACK")
                status = "dry_run_rolled_back"
            else:
                conn.execute("COMMIT")
                status = "validated"
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {
            "operation": "import",
            "status": status,
            "batch_id": batch_id,
            "records": len(records),
            "inserted": len(records) - updated,
            "updated": updated,
            "source_hash": source_hash,
            "import_batch_id": import_batch_id if not dry_run else None,
            "backup_path": str(actual_backup) if actual_backup else None,
        }
    finally:
        conn.close()


def rollback_batch(
    sqlite_path: Path,
    batch_id: str,
    *,
    dry_run: bool = False,
    backup_path: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    conn = sqlite3.connect(sqlite_path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        _ensure_schema(conn)
        rows = conn.execute(
            "SELECT question_id FROM questions WHERE source_batch = ?", (batch_id,)
        ).fetchall()
        question_ids = [int(row[0]) for row in rows]
        if not question_ids:
            return {
                "operation": "rollback",
                "status": "no_op",
                "reason": "batch_not_present",
                "batch_id": batch_id,
                "deleted_questions": 0,
                "backup_path": None,
            }
        attempts = _attempt_count(conn, question_ids)
        if attempts and not force:
            raise ValueError(
                f"No se puede revertir: el lote tiene {attempts} intentos historicos."
            )

        actual_backup: Path | None = None
        if not dry_run:
            actual_backup = backup_path or default_backup_path(sqlite_path, f"rollback-{batch_id}")
            create_backup(conn, actual_backup)

        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DELETE FROM questions WHERE source_batch = ?", (batch_id,))
            conn.execute(
                "DELETE FROM sources WHERE NOT EXISTS (SELECT 1 FROM question_sources qs WHERE qs.source_id = sources.source_id)"
            )
            rollback_hash = hashlib.sha256(batch_id.encode("utf-8")).hexdigest()
            cursor = conn.execute(
                """
                INSERT INTO import_batches(source_system, source_path, source_hash, row_count, status)
                VALUES (?, ?, ?, ?, 'validated')
                """,
                (ROLLBACK_SOURCE_SYSTEM, batch_id, rollback_hash, len(question_ids)),
            )
            rollback_import_batch_id = int(cursor.lastrowid)
            if dry_run:
                conn.execute("ROLLBACK")
                status = "dry_run_rolled_back"
            else:
                conn.execute("COMMIT")
                status = "validated"
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {
            "operation": "rollback",
            "status": status,
            "batch_id": batch_id,
            "deleted_questions": len(question_ids),
            "rollback_import_batch_id": rollback_import_batch_id if not dry_run else None,
            "backup_path": str(actual_backup) if actual_backup else None,
        }
    finally:
        conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Importador transaccional del JSONL curado de CEM Q&A.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--jsonl", type=Path, help="Lote import-ready JSONL.")
    mode.add_argument("--rollback-batch", help="batch_id que debe retirarse de la SQLite.")
    parser.add_argument("--sqlite-path", required=True, type=Path)
    parser.add_argument("--backup-path", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        if args.jsonl:
            result = import_jsonl(
                args.jsonl,
                args.sqlite_path,
                dry_run=args.dry_run,
                backup_path=args.backup_path,
                force=args.force,
            )
        else:
            result = rollback_batch(
                args.sqlite_path,
                args.rollback_batch,
                dry_run=args.dry_run,
                backup_path=args.backup_path,
                force=args.force,
            )
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise SystemExit(f"ERROR: {exc}") from exc

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for key, value in result.items():
            print(f"{key}={value}")


if __name__ == "__main__":
    main()
