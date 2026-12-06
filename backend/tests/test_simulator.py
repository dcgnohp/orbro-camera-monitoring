from unittest.mock import Mock

from simulator import loop_rtsp


def test_publisher_loops_video_to_expected_rtsp_path(tmp_path, monkeypatch):
    video = tmp_path / "sample.mp4"
    video.touch()
    monkeypatch.setattr(loop_rtsp, "VIDEO_DIR", tmp_path)
    monkeypatch.setattr(loop_rtsp, "RTSP_BASE", "rtsp://mediamtx-src:8554/")
    popen = Mock()
    monkeypatch.setattr(loop_rtsp.subprocess, "Popen", popen)

    loop_rtsp.start("sample.mp4", 3)

    command = popen.call_args.args[0]
    assert command[command.index("-stream_loop") : command.index("-stream_loop") + 2] == ["-stream_loop", "-1"]
    assert command[-1] == "rtsp://mediamtx-src:8554/sim-3-main"
