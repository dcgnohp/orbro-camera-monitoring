import random


def backoff_delay(
    attempt: int,
    base: float,
    max_backoff: float,
    rng: random.Random | None = None,
) -> float:
    """Delay before retry k (1-based): min(max, base * 2^(k-1)) * uniform(0.7, 1.3)."""
    step = max(1, attempt)
    capped = min(max_backoff, base * (2 ** (step - 1)))
    factor = (rng or random).uniform(0.7, 1.3)
    return capped * factor
