import re
from dataclasses import dataclass

from app.rag.models import SearchResult
from app.rag.text import query_terms


@dataclass(frozen=True)
class EvidenceSufficiencyResult:
    sufficient: bool
    score: float
    reason: str
    requirement: str | None


@dataclass(frozen=True)
class _TypedRequirement:
    name: str
    question_pattern: re.Pattern[str]
    evidence_pattern: re.Pattern[str]


class EvidenceSufficiencyChecker:
    """Check whether relevant passages contain the requested answer shape."""

    def __init__(self) -> None:
        flags = re.IGNORECASE | re.DOTALL
        number = r"[-+]?\d+(?:\.\d+)?"
        self._requirements = (
            _TypedRequirement(
                "hardware_model",
                re.compile(r"(?:GPU|显卡|处理器).{0,12}型号|型号.{0,12}(?:GPU|显卡|处理器)", flags),
                re.compile(r"(?:RTX|GTX|Tesla|V100|A\d{2,3}|H\d{2,3}|T4|型号\s*[:：为是])", flags),
            ),
            _TypedRequirement(
                "brand_supplier",
                re.compile(r"品牌|供应商", flags),
                re.compile(r"品牌\s*[:：为是].{1,50}供应商\s*[:：为是]", flags),
            ),
            _TypedRequirement(
                "temperature",
                re.compile(r"摄氏度|温度", flags),
                re.compile(rf"{number}\s*(?:°\s*C|℃|摄氏度)", flags),
            ),
            _TypedRequirement(
                "voltage",
                re.compile(r"电压.{0,12}(?:多少|具体|数值|伏)|多少伏", flags),
                re.compile(rf"{number}\s*(?:V|伏(?:特)?)\b", flags),
            ),
            _TypedRequirement(
                "conductivity",
                re.compile(r"电导率", flags),
                re.compile(rf"{number}\s*(?:S\s*/\s*m|西门子(?:每|/)?米)", flags),
            ),
            _TypedRequirement(
                "url",
                re.compile(r"网址|下载链接|URL", flags),
                re.compile(r"https?://|www\.", flags),
            ),
            _TypedRequirement(
                "random_seed",
                re.compile(r"随机种子|种子.{0,12}(?:数值|多少|具体)", flags),
                re.compile(rf"(?:随机)?种子.{{0,30}}{number}", flags),
            ),
            _TypedRequirement(
                "runtime",
                re.compile(r"(?:运行|模拟).{0,20}(?:耗时|多少秒|用时)", flags),
                re.compile(rf"{number}\s*(?:毫秒|秒|分钟|小时)", flags),
            ),
            _TypedRequirement(
                "resistance",
                re.compile(r"电阻.{0,12}(?:多少|具体|数值|欧姆)|多少欧姆", flags),
                re.compile(rf"{number}\s*(?:Ω|欧姆)", flags),
            ),
            _TypedRequirement(
                "affiliation_advisor",
                re.compile(r"(?:所在)?学校|指导老师|导师姓名", flags),
                re.compile(r"(?:学校|院校)\s*[:：为是].{1,40}(?:指导老师|导师)\s*[:：为是]", flags),
            ),
        )
        self._explicit_absence = re.compile(
            r"(?:未提供|未说明|未给出|没有给出|不能直接给出|无法给出|未报告)",
            flags,
        )

    def check(
        self,
        question: str,
        results: list[SearchResult],
    ) -> EvidenceSufficiencyResult:
        evidence = "\n".join(result.chunk.content for result in results)
        terms = query_terms(question)
        coverage = (
            sum(term in evidence.lower() for term in terms) / len(terms)
            if terms
            else 0.0
        )
        requirement = next(
            (
                item
                for item in self._requirements
                if item.question_pattern.search(question)
            ),
            None,
        )
        if requirement is None:
            return EvidenceSufficiencyResult(
                sufficient=True,
                score=coverage,
                reason="no_typed_requirement",
                requirement=None,
            )
        if requirement.evidence_pattern.search(evidence):
            return EvidenceSufficiencyResult(
                sufficient=True,
                score=coverage,
                reason="answer_shape_found",
                requirement=requirement.name,
            )
        if self._explicit_absence.search(evidence):
            return EvidenceSufficiencyResult(
                sufficient=False,
                score=coverage,
                reason="explicit_absence",
                requirement=requirement.name,
            )
        return EvidenceSufficiencyResult(
            sufficient=False,
            score=coverage,
            reason="missing_answer_shape",
            requirement=requirement.name,
        )
