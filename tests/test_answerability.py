import unittest

from app.rag.answerability import AnswerabilityGuard
from app.rag.calibration import CalibrationObservation, calibrate_threshold
from app.rag.evidence_sufficiency import EvidenceSufficiencyChecker
from app.rag.models import KnowledgeChunk, SearchResult


class AnswerabilityTests(unittest.TestCase):
    def test_guard_rejects_weak_reranker_evidence(self) -> None:
        result = SearchResult(
            KnowledgeChunk(1, 1, 0, "content", "doc.md"),
            score=0.02,
            reranker_score=-4.0,
        )
        guard = AnswerabilityGuard(enabled=True, reranker_threshold=-2.0)

        decision = guard.decide([result], "hybrid_rrf_reranked")

        self.assertFalse(decision.accepted)
        self.assertEqual(decision.signal, "reranker")
        self.assertEqual(decision.score, -4.0)

    def test_disabled_guard_records_score_without_rejecting(self) -> None:
        result = SearchResult(
            KnowledgeChunk(1, 1, 0, "content", "doc.md"),
            score=0.02,
            vector_score=0.2,
        )

        decision = AnswerabilityGuard(enabled=False).decide([result], "hybrid_rrf")

        self.assertTrue(decision.accepted)
        self.assertIsNone(decision.threshold)
        self.assertEqual(decision.score, 0.2)

    def test_reranked_mode_can_use_vector_signal_with_its_own_threshold(self) -> None:
        result = SearchResult(
            KnowledgeChunk(1, 1, 0, "content", "doc.md"),
            score=0.02,
            vector_score=0.45,
            reranker_score=4.0,
        )
        guard = AnswerabilityGuard(
            enabled=True,
            reranker_threshold=0.5,
            reranked_signal="vector",
        )

        decision = guard.decide([result], "hybrid_rrf_reranked")

        self.assertFalse(decision.accepted)
        self.assertEqual(decision.signal, "vector")
        self.assertEqual(decision.threshold, 0.5)

    def test_typed_answer_requirement_rejects_related_but_missing_value(self) -> None:
        result = SearchResult(
            KnowledgeChunk(
                1,
                1,
                0,
                "模型只描述几何贯通，不能直接给出微构体的等效电阻。",
                "paper.pdf",
            ),
            score=0.9,
            vector_score=0.9,
        )
        guard = AnswerabilityGuard(
            enabled=True,
            vector_threshold=0.4,
            evidence_sufficiency_checker=EvidenceSufficiencyChecker(),
        )

        decision = guard.decide(
            [result],
            "hybrid_rrf",
            question="等效电阻具体是多少欧姆？",
        )

        self.assertFalse(decision.accepted)
        self.assertEqual(decision.reason, "explicit_absence")
        self.assertEqual(decision.evidence_requirement, "resistance")

    def test_typed_answer_requirement_accepts_matching_answer_shape(self) -> None:
        result = SearchResult(
            KnowledgeChunk(1, 1, 0, "左右电极电压为 5 V。", "paper.pdf"),
            score=0.9,
            vector_score=0.9,
        )
        guard = AnswerabilityGuard(
            enabled=True,
            vector_threshold=0.4,
            evidence_sufficiency_checker=EvidenceSufficiencyChecker(),
        )

        decision = guard.decide(
            [result],
            "hybrid_rrf",
            question="左右电极之间施加的电压具体是多少伏？",
        )

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.reason, "accepted")
        self.assertEqual(decision.evidence_requirement, "voltage")

    def test_disabled_guard_records_sufficiency_without_rejecting(self) -> None:
        result = SearchResult(
            KnowledgeChunk(1, 1, 0, "没有给出 GPU 型号。", "paper.pdf"),
            score=0.9,
            vector_score=0.9,
        )
        guard = AnswerabilityGuard(
            enabled=False,
            evidence_sufficiency_checker=EvidenceSufficiencyChecker(),
        )

        decision = guard.decide(
            [result],
            "hybrid_rrf",
            question="使用的 GPU 型号是什么？",
        )

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.reason, "guard_disabled")
        self.assertEqual(decision.evidence_requirement, "hardware_model")

    def test_missing_typed_answer_shapes_cover_enterprise_hard_negatives(self) -> None:
        checker = EvidenceSufficiencyChecker()
        result = SearchResult(
            KnowledgeChunk(1, 1, 0, "论文讨论了相关实验和模型，但没有该具体信息。", "paper.pdf"),
            score=0.9,
        )
        cases = {
            "GPU 型号是什么？": "hardware_model",
            "填料品牌和供应商分别是谁？": "brand_supplier",
            "实验温度是多少摄氏度？": "temperature",
            "施加的电压具体是多少伏？": "voltage",
            "材料电导率是多少西门子每米？": "conductivity",
            "原始数据下载网址是什么？": "url",
            "固定的随机种子具体数值是多少？": "random_seed",
            "完整运行一次模拟耗时多少秒？": "runtime",
            "作者所在学校和指导老师姓名是什么？": "affiliation_advisor",
        }

        for question, requirement in cases.items():
            with self.subTest(question=question):
                decision = checker.check(question, [result])
                self.assertFalse(decision.sufficient)
                self.assertEqual(decision.requirement, requirement)

    def test_calibration_respects_minimum_answerable_recall(self) -> None:
        observations = [
            CalibrationObservation(True, 0.9),
            CalibrationObservation(True, 0.8),
            CalibrationObservation(True, 0.7),
            CalibrationObservation(False, 0.4),
            CalibrationObservation(False, 0.3),
        ]

        metrics = calibrate_threshold(observations, min_answerable_recall=1.0)

        self.assertEqual(metrics.answerable_recall, 1.0)
        self.assertEqual(metrics.no_answer_accuracy, 1.0)
        self.assertGreater(metrics.threshold, 0.4)
        self.assertLess(metrics.threshold, 0.7)
        self.assertTrue(metrics.constraint_satisfied)

    def test_calibration_reports_unsatisfied_constraint_for_missing_positive_score(self) -> None:
        observations = [
            CalibrationObservation(True, None),
            CalibrationObservation(True, 0.9),
            CalibrationObservation(False, 0.4),
        ]

        metrics = calibrate_threshold(observations, min_answerable_recall=1.0)

        self.assertFalse(metrics.constraint_satisfied)


if __name__ == "__main__":
    unittest.main()
