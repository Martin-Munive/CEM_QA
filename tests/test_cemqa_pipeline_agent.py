import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import cemqa_pipeline_agent as pipeline


def rejected_record() -> dict:
    return {
        "question_uid": "CEMQA-TEST-0001",
        "status": "rejected",
        "question": {"stem": ""},
        "options": {"correct": [], "distractors": []},
        "quality": {"single_best_answer": False},
        "dedupe": {"fingerprint": "duplicate"},
    }


class RejectedQuestionTests(unittest.TestCase):
    def test_rejected_question_is_terminal_for_worklists_and_risk(self) -> None:
        record = rejected_record()

        gap = pipeline.gap_summary(record)
        risk = pipeline.risk_profile(record)
        audit = pipeline.curation_quality_audit(record)

        self.assertEqual(gap["blocking_issues"], [])
        self.assertEqual(risk["route"], "rejected")
        self.assertFalse(risk["candidate_allowed"])
        self.assertFalse(risk["needs_human_review"])
        self.assertEqual(audit["issues"], [])
        self.assertEqual(audit["warnings"], [])

    def test_promote_excludes_rejected_from_ready_and_blocked_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            source = root / "draft.jsonl"
            ready = root / "ready.jsonl"
            blocked = root / "blocked.jsonl"
            source.write_text(
                json.dumps(rejected_record(), ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            args = argparse.Namespace(
                jsonl=source,
                out_jsonl=ready,
                blocked_jsonl=blocked,
                include_human_reviewed=False,
                json=False,
            )

            pipeline.command_promote_import_ready(args)

            self.assertEqual(ready.read_text(encoding="utf-8").strip(), "")
            self.assertEqual(blocked.read_text(encoding="utf-8").strip(), "")


if __name__ == "__main__":
    unittest.main()
