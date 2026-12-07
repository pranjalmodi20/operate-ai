import hashlib
import json
import math
import struct
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_validator

from app.domain.predictions import FEATURE_LABELS, FEATURE_NAMES, Features

FORMAT_VERSION = 1
MIN_STAGE_SIZES = (100, 25, 25, 40)
MIN_STAGE_CLASS_COUNTS = (20, 5, 5, 10)
MAX_ARTIFACT_BYTES = 1_000_000
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Coefficient = Annotated[FiniteFloat, Field(ge=-1e9, le=1e9)]
Vector = Annotated[
    list[Coefficient], Field(min_length=len(FEATURE_NAMES), max_length=len(FEATURE_NAMES))
]


class DataModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metrics(DataModel):
    precision: Probability
    recall: Probability
    f1: Probability
    pr_auc: Probability
    roc_auc: Probability
    brier: Probability


class Node(DataModel):
    feature: Annotated[int, Field(ge=-1, lt=len(FEATURE_NAMES))]
    value: Coefficient
    left: Annotated[int, Field(ge=0, le=127)] = 0
    right: Annotated[int, Field(ge=0, le=127)] = 0


Tree = Annotated[list[Node], Field(min_length=1, max_length=127)]


class Estimator(DataModel):
    family: Literal["logistic", "forest", "boosting"]
    intercept: Coefficient = 0
    weights: Vector | None = None
    learning_rate: Probability = 0
    trees: Annotated[list[Tree], Field(max_length=96)] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_structure(self):
        if self.family == "logistic":
            if self.weights is None or self.trees:
                raise ValueError("Invalid logistic estimator.")
            return self
        if not self.trees or self.weights is not None:
            raise ValueError("Invalid tree ensemble.")
        if self.family == "boosting" and not self.learning_rate:
            raise ValueError("Missing boosting learning rate.")
        for tree in self.trees:
            for index, node in enumerate(tree):
                if node.feature != -1:
                    if not index < node.left < len(tree) or not index < node.right < len(tree):
                        raise ValueError("Invalid branch target.")
                elif self.family == "forest" and not 0 <= node.value <= 1:
                    raise ValueError("Invalid leaf probability.")
        return self


class Stage(DataModel):
    count: Annotated[int, Field(ge=0)]
    positives: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def validate_counts(self):
        if self.positives > self.count:
            raise ValueError("Invalid class counts.")
        return self


class Artifact(DataModel):
    format_version: Literal[1] = FORMAT_VERSION
    feature_version: Annotated[int, Field(gt=0)]
    workspace_id: UUID
    source: Literal["workspace_history", "synthetic"]
    dataset_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    sklearn_version: Annotated[str, Field(max_length=40)]
    stages: tuple[Stage, Stage, Stage, Stage]
    estimator: Estimator
    reference: Features
    calibration_slope: Coefficient
    calibration_intercept: Coefficient
    classification_threshold: Probability
    test: Metrics
    rules: Metrics

    def version(self) -> str:
        return hashlib.sha256(
            json.dumps(self.model_dump(mode="json"), sort_keys=True, allow_nan=False).encode()
        ).hexdigest()

    def eligible(self) -> bool:
        return (
            self.source == "workspace_history"
            and self.calibration_slope > 0
            and all(
                stage.count >= minimum
                and min(stage.positives, stage.count - stage.positives) >= classes
                for stage, minimum, classes in zip(
                    self.stages, MIN_STAGE_SIZES, MIN_STAGE_CLASS_COUNTS, strict=True
                )
            )
            and self.test.pr_auc >= self.rules.pr_auc + 0.02
            and self.test.brier < self.rules.brier
        )


def sigmoid(score: float) -> float:
    return 1 / (1 + math.exp(-max(-40, min(40, score))))


def logit(probability: float) -> float:
    p = min(1 - 1e-6, max(1e-6, probability))
    return math.log(p / (1 - p))


def tree_value(tree, values):
    index = 0
    while tree[index].feature != -1:
        node = tree[index]
        index = node.left if values[node.feature] <= node.value else node.right
    return tree[index].value


def raw_probability(model: Estimator, values: list[float]) -> float:
    if model.family == "logistic":
        return sigmoid(
            model.intercept
            + sum(weight * value for weight, value in zip(model.weights, values, strict=True))
        )
    # sklearn trees compare float32 feature inputs to double-precision thresholds.
    rounded = [struct.unpack("f", struct.pack("f", value))[0] for value in values]
    leaves = sum(tree_value(tree, rounded) for tree in model.trees)
    if model.family == "forest":
        return leaves / len(model.trees)
    return sigmoid(model.intercept + model.learning_rate * leaves)


def probability(artifact: Artifact, features: Features) -> float:
    score = logit(raw_probability(artifact.estimator, features.vector()))
    return sigmoid(artifact.calibration_intercept + artifact.calibration_slope * score)


def explanations(artifact: Artifact, features: Features, score: float) -> list[dict]:
    current = features.model_dump()
    reference = artifact.reference.model_dump()
    evidence = []
    for field in FEATURE_NAMES:
        if field == "estimate_missing":
            continue
        update = {field: reference[field]}
        if field == "estimated_minutes":
            update["estimate_missing"] = reference["estimate_missing"]
        try:
            comparison = Features.model_validate(current | update)
        except ValidationError:
            continue
        change = round(score - probability(artifact, comparison), 4)
        if change:
            evidence.append(
                {
                    "feature": field,
                    "label": FEATURE_LABELS[field],
                    "value": current[field],
                    "reference_value": reference[field],
                    "probability_difference": change,
                }
            )
    return sorted(evidence, key=lambda item: -abs(item["probability_difference"]))[:3]


@lru_cache(maxsize=16)
def read_artifact(path: Path, identity: tuple[int, int, int]) -> Artifact | None:
    try:
        with path.open("rb") as stream:
            payload = stream.read(MAX_ARTIFACT_BYTES + 1)
        if len(payload) <= MAX_ARTIFACT_BYTES:
            return Artifact.model_validate_json(payload)
    except (OSError, ValueError):
        pass
    return None


def load_model(directory: str | None, workspace: UUID, feature_version: int) -> Artifact | None:
    if not directory:
        return None
    path = Path(directory) / f"{workspace}.json"
    try:
        stat = path.stat()
        if not path.is_file() or stat.st_size > MAX_ARTIFACT_BYTES:
            return None
        artifact = read_artifact(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except OSError:
        return None
    if (
        artifact
        and artifact.workspace_id == workspace
        and artifact.feature_version == feature_version
        and artifact.eligible()
    ):
        return artifact
    return None
