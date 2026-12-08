from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from time import perf_counter

from app.core.logging import logger


@dataclass
class AIUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@contextmanager
def observe_ai(
    provider: str,
    model: str,
    operation: str,
    *,
    input_rate: Decimal | None = None,
    output_rate: Decimal | None = None,
) -> Iterator[AIUsage]:
    started = perf_counter()
    usage = AIUsage()
    outcome = "failed"
    try:
        yield usage
        outcome = "completed"
    finally:
        estimate = None
        if (
            usage.input_tokens is not None
            and usage.output_tokens is not None
            and input_rate is not None
            and (output_rate is not None or usage.output_tokens == 0)
        ):
            estimate = str(
                (usage.input_tokens * input_rate + usage.output_tokens * (output_rate or 0))
                / 1_000_000
            )
        logger.info(
            "ai_provider_attempt",
            extra={
                "provider": provider,
                "model": model,
                "operation": operation,
                "outcome": outcome,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "estimated_usd": estimate,
            },
        )
