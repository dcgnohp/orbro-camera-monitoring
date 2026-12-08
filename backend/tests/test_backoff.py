import random

from app.services.backoff import backoff_delay
def test_backoff_grows_caps_and_is_repeatable():
    import random

    rng = random.Random(41)
    delays = [backoff_delay(i, 1, 4, rng) for i in range(1, 6)]
    assert all(0.7 <= delay <= 5.2 for delay in delays)
    assert delays[-1] <= 5.2
    assert backoff_delay(1, 2, 10, random.Random(1)) == backoff_delay(1, 2, 10, random.Random(1))
