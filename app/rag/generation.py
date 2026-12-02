from dataclasses import dataclass
from time import perf_counter
from typing import Any

from app.rag.citations import CitationContext, CitationValidation


@dataclass(frozen=True)
class GroundedAnswerResult:
    validation: CitationValidation
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    retry_count: int


class GroundedAnswerGenerator:
    """Generate, validate and trace a grounded answer behind one interface."""

    def __init__(self, client: Any, *, model: str, max_tokens: int = 1000) -> None:
        self._client = client
        self._model = model
        self._max_tokens = max_tokens

    def generate(
        self,
        question: str,
        citation_context: CitationContext,
    ) -> GroundedAnswerResult:
        started = perf_counter()
        system_prompt = (
            "你是严谨的中文知识库问答助手。只能使用给出的资料回答，不得补充资料中不存在的事实。"
            "每个事实性结论末尾必须标注一个或多个引用，格式只能是[资料 1]、[资料 2]。"
            "只能引用实际提供的资料编号。若资料不能回答，只输出“资料中没有足够信息。”"
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"知识库资料：\n\n{citation_context.prompt}\n\n用户问题：\n{question}",
            },
        ]
        answer, prompt_tokens, completion_tokens = self._complete(messages)
        validation = citation_context.validate(answer)
        retry_count = 0

        if validation.status in {"missing", "invalid"}:
            allowed = "、".join(
                f"[资料 {item.reference}]" for item in citation_context.evidence
            )
            retry_messages = [
                *messages,
                {"role": "assistant", "content": answer},
                {
                    "role": "user",
                    "content": (
                        f"上一版引用不合规。请重新回答，只能使用这些引用：{allowed}。"
                        "每个事实性结论必须带引用；若无法做到，只输出“资料中没有足够信息。”"
                    ),
                },
            ]
            retry_answer, retry_prompt_tokens, retry_completion_tokens = self._complete(
                retry_messages
            )
            prompt_tokens += retry_prompt_tokens
            completion_tokens += retry_completion_tokens
            retry_count = 1
            validation = citation_context.validate(retry_answer)
            if validation.status in {"missing", "invalid"}:
                validation = citation_context.validate("资料中没有足够信息。")

        return GroundedAnswerResult(
            validation=validation,
            latency_ms=round((perf_counter() - started) * 1000, 3),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            retry_count=retry_count,
        )

    def _complete(self, messages: list[dict[str, str]]) -> tuple[str, int, int]:
        response = self._client.chat.completions.create(
            model=self._model,
            temperature=0.1,
            max_tokens=self._max_tokens,
            messages=messages,
        )
        usage = getattr(response, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        answer = response.choices[0].message.content or "资料中没有足够信息。"
        return answer, prompt_tokens, completion_tokens
