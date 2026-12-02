import unittest
from collections import Counter

from app.rag.dataset_split import select_split, stratified_split
from app.rag.evaluation import RetrievalCase


def make_case(index: int, category: str, answerable: bool = True) -> RetrievalCase:
    return RetrievalCase(
        question=f"question-{category}-{index}",
        relevant_chunk_ids=frozenset({index}) if answerable else frozenset(),
        category=category,
        answerable=answerable,
    )


class DatasetSplitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cases = (
            [make_case(index, "fact") for index in range(10)]
            + [make_case(index + 20, "method") for index in range(6)]
            + [make_case(index + 40, "unanswerable", False) for index in range(5)]
        )

    def test_split_is_deterministic_disjoint_and_complete(self) -> None:
        first = stratified_split(self.cases, calibration_fraction=0.7, seed="fixed")
        second = stratified_split(list(reversed(self.cases)), calibration_fraction=0.7, seed="fixed")

        calibration_questions = {case.question for case in first.calibration}
        test_questions = {case.question for case in first.test}
        self.assertEqual(first, second)
        self.assertFalse(calibration_questions.intersection(test_questions))
        self.assertEqual(calibration_questions | test_questions, {case.question for case in self.cases})

    def test_split_preserves_each_multi_item_stratum(self) -> None:
        split = stratified_split(self.cases, calibration_fraction=0.7, seed="fixed")
        calibration_groups = Counter((case.category, case.answerable) for case in split.calibration)
        test_groups = Counter((case.category, case.answerable) for case in split.test)

        self.assertEqual(set(calibration_groups), set(test_groups))
        self.assertEqual(len(split.calibration), 14)
        self.assertEqual(len(split.test), 7)

    def test_select_all_preserves_original_order(self) -> None:
        self.assertEqual(select_split(self.cases, "all"), self.cases)


if __name__ == "__main__":
    unittest.main()
