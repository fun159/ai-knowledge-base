import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

from app.rag.dataset_split import stratified_split
from app.rag.evaluation import RetrievalCase
from app.rag.evaluation_dataset import read_evaluation_dataset, require_calibratable


class EvaluationDatasetTests(unittest.TestCase):
    def test_acm_dataset_has_balanced_versioned_cases(self) -> None:
        dataset_path = Path(__file__).parents[1] / "evaluation" / "acm2604396_v1.json"
        payload = json.loads(dataset_path.read_text(encoding="utf-8"))
        cases = payload["cases"]

        self.assertEqual(payload["dataset_id"], "acm2604396-v1")
        self.assertEqual(len(cases), 40)
        self.assertEqual(len({case["question"] for case in cases}), 40)
        self.assertEqual(Counter(case["answerable"] for case in cases), {True: 35, False: 5})
        self.assertEqual(
            set(case["category"] for case in cases),
            {"fact", "method", "multi_hop", "summary", "unanswerable"},
        )
        for case in cases:
            self.assertEqual(bool(case["relevant_sources"]), case["answerable"])

    def test_acm_dataset_has_reproducible_calibration_and_validation_sizes(self) -> None:
        dataset_path = Path(__file__).parents[1] / "evaluation" / "acm2604396_v1.json"
        raw_cases = json.loads(dataset_path.read_text(encoding="utf-8"))["cases"]
        cases = [
            RetrievalCase(
                question=item["question"],
                relevant_chunk_ids=frozenset({index + 1}) if item["answerable"] else frozenset(),
                category=item["category"],
                answerable=item["answerable"],
            )
            for index, item in enumerate(raw_cases)
        ]

        split = stratified_split(cases, calibration_fraction=0.7, seed="20261027")

        self.assertEqual(len(split.calibration), 25)
        self.assertEqual(len(split.test), 15)
        self.assertEqual(sum(case.answerable for case in split.calibration), 22)
        self.assertEqual(sum(case.answerable for case in split.test), 13)

    def test_frozen_test_is_disjoint_and_blocked_from_calibration(self) -> None:
        evaluation_dir = Path(__file__).parents[1] / "evaluation"
        development = read_evaluation_dataset(evaluation_dir / "acm2604396_v1.json")
        frozen = read_evaluation_dataset(evaluation_dir / "acm2604396_frozen_test_v1.json")

        self.assertTrue(frozen.metadata["frozen"])
        self.assertEqual(len(frozen.cases), 20)
        self.assertEqual(Counter(case["answerable"] for case in frozen.cases), {True: 15, False: 5})
        self.assertFalse(
            {case["question"] for case in development.cases}
            & {case["question"] for case in frozen.cases}
        )
        with self.assertRaisesRegex(ValueError, "frozen for final testing"):
            require_calibratable(frozen)

    def test_frozen_test_hash_matches_recorded_result(self) -> None:
        evaluation_dir = Path(__file__).parents[1] / "evaluation"
        dataset_path = evaluation_dir / "acm2604396_frozen_test_v1.json"
        result_path = evaluation_dir / "results" / "acm2604396_frozen_test_v1_20261028.json"
        result = json.loads(result_path.read_text(encoding="utf-8"))

        digest = hashlib.sha256(dataset_path.read_bytes()).hexdigest().upper()

        self.assertEqual(digest, result["dataset_sha256"])
        self.assertEqual(result["status"], "frozen_reported_no_tuning")


if __name__ == "__main__":
    unittest.main()
