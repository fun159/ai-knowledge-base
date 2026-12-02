import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class EvaluationDatasetDefinition:
    metadata: dict
    cases: list[dict]


def read_evaluation_dataset(path: Path) -> EvaluationDatasetDefinition:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return EvaluationDatasetDefinition(metadata={}, cases=payload)
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ValueError("evaluation dataset must be a list or an object with a cases list")
    return EvaluationDatasetDefinition(
        metadata={key: value for key, value in payload.items() if key != "cases"},
        cases=payload["cases"],
    )


def require_calibratable(dataset: EvaluationDatasetDefinition) -> None:
    if dataset.metadata.get("frozen") is True:
        dataset_id = dataset.metadata.get("dataset_id", "unknown")
        raise ValueError(
            f"dataset {dataset_id} is frozen for final testing and cannot be used for calibration"
        )
