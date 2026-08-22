import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import import_curated_jsonl_to_sqlite as importer


SCHEMA_PATH = PROJECT_DIR / "schema" / "sqlite" / "001_initial_schema.sql"


def synthetic_record(uid: str = "CEMQA-TEST-0001", batch_id: str = "BATCH-TEST-001") -> dict:
    return {
        "question_uid": uid,
        "status": "ready_for_import",
        "dataset_scope": "private",
        "batch": {"batch_id": batch_id},
        "question": {
            "stem": "Pregunta sintetica sin contenido clinico real.",
            "difficulty": "intermediate",
            "question_type": "single_best_answer",
            "high_yield_concept": "Concepto sintetico.",
            "clinical_conduct": "Conducta sintetica.",
        },
        "options": {
            "correct": [f"Correcta {index}" for index in range(1, 5)],
            "distractors": [f"Distractor {index}" for index in range(1, 12)],
        },
        "explanation": {"rationale": "Explicacion sintetica."},
        "classifications": [
            {
                "axis_code": "topic",
                "term_code": "synthetic-topic",
                "term_name": "Tema sintetico",
                "weight": 1.0,
                "is_primary": True,
                "rationale": "Prueba.",
            },
            {
                "axis_code": "organ_system",
                "term_code": "synthetic-system",
                "term_name": "Sistema sintetico",
                "weight": 1.0,
                "is_primary": True,
                "rationale": "Prueba.",
            },
        ],
        "evidence": [
            {
                "organization": "Organizacion sintetica",
                "source_type": "demo",
                "title": "Fuente sintetica",
                "url": "https://example.invalid/source",
                "year": 2026,
                "note": "Solo para pruebas.",
            }
        ],
        "source_exam": {"source_question_no": 1},
    }


class CuratedImporterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.database = self.root / "cemqa.sqlite"
        self.jsonl = self.root / "batch.import-ready.jsonl"
        conn = sqlite3.connect(self.database)
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.close()
        self.write_records([synthetic_record()])

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_records(self, records: list[dict]) -> None:
        self.jsonl.write_text(
            "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
            encoding="utf-8",
        )

    def scalar(self, sql: str, parameters: tuple = ()) -> int:
        conn = sqlite3.connect(self.database)
        try:
            return int(conn.execute(sql, parameters).fetchone()[0])
        finally:
            conn.close()

    def test_import_maps_question_options_classifications_and_source(self) -> None:
        backup = self.root / "before.sqlite"
        result = importer.import_jsonl(self.jsonl, self.database, backup_path=backup)

        self.assertEqual(result["status"], "validated")
        self.assertEqual(result["inserted"], 1)
        self.assertTrue(backup.exists())
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM questions"), 1)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM answer_options"), 15)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM answer_options WHERE option_kind = 'correct'"), 4)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM question_classifications"), 2)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM question_sources"), 1)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM import_batches WHERE status = 'validated'"), 1)

    def test_repeated_hash_is_no_op(self) -> None:
        importer.import_jsonl(self.jsonl, self.database, backup_path=self.root / "first.sqlite")
        result = importer.import_jsonl(self.jsonl, self.database)

        self.assertEqual(result["status"], "no_op")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM questions"), 1)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM answer_options"), 15)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM import_batches"), 1)

    def test_dry_run_rolls_back_every_write(self) -> None:
        result = importer.import_jsonl(self.jsonl, self.database, dry_run=True)

        self.assertEqual(result["status"], "dry_run_rolled_back")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM questions"), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM import_batches"), 0)

    def test_rollback_removes_batch_and_preserves_a_backup(self) -> None:
        importer.import_jsonl(self.jsonl, self.database, backup_path=self.root / "before-import.sqlite")
        backup = self.root / "before-rollback.sqlite"
        result = importer.rollback_batch(self.database, "BATCH-TEST-001", backup_path=backup)

        self.assertEqual(result["deleted_questions"], 1)
        self.assertTrue(backup.exists())
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM questions"), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM sources"), 0)

    def test_rollback_refuses_to_destroy_attempt_history(self) -> None:
        importer.import_jsonl(self.jsonl, self.database, backup_path=self.root / "before-import.sqlite")
        conn = sqlite3.connect(self.database)
        conn.execute("INSERT INTO users(display_name) VALUES ('Prueba')")
        user_id = int(conn.execute("SELECT user_id FROM users").fetchone()[0])
        question_id = int(conn.execute("SELECT question_id FROM questions").fetchone()[0])
        conn.execute(
            "INSERT INTO attempts(user_id, question_id, is_correct) VALUES (?, ?, 1)",
            (user_id, question_id),
        )
        conn.commit()
        conn.close()

        with self.assertRaisesRegex(ValueError, "intentos historicos"):
            importer.rollback_batch(self.database, "BATCH-TEST-001")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM questions"), 1)


if __name__ == "__main__":
    unittest.main()
