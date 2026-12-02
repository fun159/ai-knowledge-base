import re


DEFAULT_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("导通", ("贯通", "连通")),
    ("贯通", ("导通", "连通")),
    ("连通", ("导通", "贯通")),
    ("填充", ("填料",)),
    ("填料", ("填充", "介质")),
    ("可靠", ("统计安全", "置信下限")),
    ("统计安全", ("可靠", "置信下限")),
    ("局限", ("不足", "缺点")),
    ("验证", ("检验", "复核")),
    ("方案", ("配比", "组合")),
    ("成本", ("单价", "价格")),
    ("约束", ("条件", "判据")),
)


class QueryExpander:
    """Expand a query deterministically without external model calls."""

    def __init__(
        self,
        aliases: tuple[tuple[str, tuple[str, ...]], ...] = DEFAULT_ALIASES,
    ) -> None:
        self._aliases = aliases

    def expand(self, query: str) -> str:
        normalized = re.sub(r"\s+", " ", query).strip()
        additions: list[str] = []
        for trigger, aliases in self._aliases:
            if trigger in normalized:
                additions.extend(alias for alias in aliases if alias not in normalized)
        if not additions:
            return normalized
        return f"{normalized} {' '.join(dict.fromkeys(additions))}"
