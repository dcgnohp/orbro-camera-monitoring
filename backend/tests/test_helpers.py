from datetime import datetime, timedelta, timezone
import random

import pytest

from app.services.backoff import backoff_delay
from app.services.health_monitor import no_frame_expired
from app.utils.stream import playback_urls, rewrite_source_url, stream_path


def test_stream_path_and_playback_urls():
    assert stream_path(7) == "cam-7-main"
    assert stream_path(7, "sub") == "cam-7-sub"
    with pytest.raises(ValueError):
        stream_path(7, "other")
    assert playback_urls("rtsp://host/", "http://host/", "http://host/", "cam-7-main")["hls"] == (
        "http://host/cam-7-main/index.m3u8"
    )


def test_rewrite_source_url_only_rewrites_configured_host():
    assert rewrite_source_url("rtsp://127.0.0.1:8654/a", "127.0.0.1:8654", "mtx:8554") == "rtsp://mtx:8554/a"
    assert rewrite_source_url("rtsp://camera/a", "127.0.0.1:8654", "mtx:8554") == "rtsp://camera/a"


def test_backoff_is_exponential_capped_and_jittered():
    rng = random.Random(11)
    first = backoff_delay(1, 1, 5, rng)
    second = backoff_delay(2, 1, 5, random.Random(11))
    capped = backoff_delay(10, 1, 5, random.Random(11))
    assert 0.7 <= first <= 1.3
    assert second == pytest.approx(first * 2)
    assert 3.5 <= capped <= 6.5


def test_no_frame_timeout_boundary():
    now = datetime.now(timezone.utc)
    assert not no_frame_expired(None, now, 5)
    assert not no_frame_expired(now - timedelta(seconds=5), now, 5)
    assert no_frame_expired(now - timedelta(seconds=5.1), now, 5)
