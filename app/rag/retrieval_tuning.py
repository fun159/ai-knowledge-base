from dataclasses import dataclass


@dataclass(frozen=True)
class RetrievalTuning:
    """One configuration object for reproducible retrieval ablations."""

    candidate_multiplier: int = 4
    keyword_idf_enabled: bool = True
    query_expansion_enabled: bool = True
    neighbor_expansion_radius: int = 1
    neighbor_score_decay: float = 0.72

    def __post_init__(self) -> None:
        if self.candidate_multiplier <= 0:
            raise ValueError("candidate_multiplier must be positive")
        if self.neighbor_expansion_radius < 0:
            raise ValueError("neighbor_expansion_radius cannot be negative")
        if not 0 < self.neighbor_score_decay <= 1:
            raise ValueError("neighbor_score_decay must be in (0, 1]")

    @classmethod
    def baseline(cls) -> "RetrievalTuning":
        return cls(
            candidate_multiplier=3,
            keyword_idf_enabled=False,
            query_expansion_enabled=False,
            neighbor_expansion_radius=0,
        )
