import unittest
from types import SimpleNamespace

from app.rag.citations import CitationContext
from app.rag.generation import GroundedAnswerGenerator
from app.rag.models import KnowledgeChunk, SearchResult


def response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
    )


def citation_context() -> CitationContext:
    return CitationContext.from_results(
        [
            SearchResult(
                chunk=KnowledgeChunk(
                    id=1,
                    document_id=16,
                    chunk_index=40,
                    content="微构体区域定义为边长 10000 nm 的立方体。",
                    filename="report.pdf",
                    heading_path="模型定义",
                    page_number=10,
                ),
                score=1.0,
            )
        ]
    )


class GroundedAnswerTests(unittest.TestCase):
    def test_retries_an_uncited_answer_and_accepts_a_valid_rewrite(self) -> None:
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=CallSequence([
                        response("区域是一个立方体。"),
                        response("区域是一个边长 10000 nm 的立方体。[资料 1]"),
                    ])
                )
            )
        )
        generator = GroundedAnswerGenerator(client, model="test-model")

        result = generator.generate("区域是什么？", citation_context())

        self.assertEqual(result.validation.status, "verified")
        self.assertEqual(result.validation.references, (1,))
        self.assertEqual(result.retry_count, 1)
        self.assertEqual(result.prompt_tokens, 200)
        self.assertEqual(result.completion_tokens, 40)
        self.assertGreaterEqual(result.latency_ms, 0)

    def test_falls_back_to_abstention_after_two_invalid_answers(self) -> None:
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=CallSequence([
                        response("错误编号。[资料 9]"),
                        response("仍然没有引用。"),
                    ])
                )
            )
        )
        generator = GroundedAnswerGenerator(client, model="test-model")

        result = generator.generate("区域是什么？", citation_context())

        self.assertEqual(result.validation.status, "abstained")
        self.assertTrue(result.validation.abstained)
        self.assertEqual(result.validation.answer, "资料中没有足够信息。")


class CallSequence:
    def __init__(self, responses: list) -> None:
        self._responses = iter(responses)

    def __call__(self, **_kwargs):
        return next(self._responses)


if __name__ == "__main__":
    unittest.main()
