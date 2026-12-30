"""Video recordings, through the API, with fake models and small real video files."""

import io
import time

import av
import pytest
from PIL import Image

from app.processing.videos import _look, _sound, clock

from .fakes import COLORS
from .test_sync_and_ask import HR, ask, sync


def video(colors=("red", "blue"), seconds=40, sound=True, kind="mp4") -> bytes:
    """One colour after the other, two frames per second."""
    out = io.BytesIO()
    with av.open(out, "w", format=kind) as file:
        pictures = file.add_stream("mpeg4", rate=2)
        pictures.width, pictures.height, pictures.pix_fmt = 160, 120, "yuv420p"
        audio = file.add_stream("aac", rate=16000) if sound else None
        for i in range(seconds * 2):
            image = Image.new("RGB", (160, 120), COLORS[colors[i * len(colors) // (seconds * 2)]])
            file.mux(pictures.encode(av.VideoFrame.from_image(image)))
        file.mux(pictures.encode())
        if audio:
            for i in range(seconds * 16):
                frame = av.AudioFrame(format="fltp", layout="mono", samples=1000)
                for plane in frame.planes:
                    plane.update(bytes(plane.buffer_size))
                frame.sample_rate, frame.pts = 16000, i * 1000
                file.mux(audio.encode(frame))
            file.mux(audio.encode())
    return out.getvalue()


def test_video_is_read_stored_and_played(client, drive):
    data = video()
    drive.file("v", "Launch_call.mp4", data, "video/mp4")
    assert sync(client)["added"] == 1
    doc = client.get("/documents").json()[0]
    assert doc["video"]["duration"] == pytest.approx(40, abs=1)
    assert doc["video"]["transcript"][1] == [2.0, 5.0, "The launch moved to March."]
    seen = [s["description"] for s in doc["video"]["scenes"]]
    assert seen == ["A red approval diagram.", "A blue approval diagram."]  # same frames once
    assert client.get(doc["image_url"]).headers["content-type"] == "image/jpeg"
    part = client.get(doc["video_url"], headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content == data[:100]


def test_answer_points_to_the_second(client, drive):
    drive.file("v", "call.mp4", video(), "video/mp4")
    sync(client)
    result = ask(client, "launch moved March")
    source = result["citations"][0]
    assert source["type"] == "video" and source["video_url"] == "/videos/v"
    assert source["time"] == 0 and source["page"] is None
    source = ask(client, "blue approval diagram at screen")["citations"][0]
    assert source["type"] == "video"


def test_silent_video_and_unchanged_video(client, drive, services):
    data = video(sound=False)
    drive.file("v", "silent.mp4", data, "video/mp4")
    sync(client)
    heard = services.video_reader.transcriber
    assert heard.heard == 0 and client.get("/documents").json()[0]["status"] == "indexed"
    assert sync(client)["unchanged"] == 1
    drive.file("copy", "with sound.mp4", video(), "video/mp4")
    sync(client)
    drive.file("again", "same.mp4", video(), "video/mp4")
    sync(client)
    assert heard.heard == 1  # a copy is not transcribed again


def test_damaged_big_and_deleted_videos(client, drive, services):
    drive.file("bad", "bad.mp4", b"not a video", "video/mp4")
    drive.file("v", "good.mp4", video(), "video/mp4")
    sync(client)
    docs = {d["doc_id"]: d for d in client.get("/documents").json()}
    assert docs["bad"]["reason"] == "Video is damaged" and docs["v"]["status"] == "indexed"
    del drive.items["v"], drive.items["bad"]
    services.settings.max_video_mb = 0
    drive.file("big", "big.mp4", video(), "video/mp4")
    sync(client)
    assert client.get("/documents").json()[0]["reason"] == "Larger than 0 MB"
    assert client.get("/videos/v").status_code == 404
    assert list(services.videos.folder.iterdir()) == []


def test_restricted_video_stays_hidden(client, drive):
    drive.folder("Restricted")
    drive.file("v", "secret.mp4", video(), "video/mp4", "Restricted")
    sync(client)
    assert client.get("/videos/v").status_code == client.get("/images/v").status_code == 404
    assert client.get("/videos/v", headers=HR).status_code == 200


def test_length_is_measured_when_the_file_does_not_say(tmp_path):
    path = tmp_path / "x.ts"
    path.write_bytes(video(sound=False, kind="mpegts"))
    duration, sound, frames = _look(path, 8)
    assert duration == pytest.approx(40, abs=2) and not sound and len(frames) == 2
    assert [clock(5), clock(65), clock(3661)] == ["0:05", "1:05", "1:01:01"]


def test_numbers_of_the_last_sync(client, drive, services):
    assert client.get("/sync-drive/latest").json() is None
    drive.file("t", "a.txt", b"The office opens at nine.")
    drive.file("v", "v.mp4", video(), "video/mp4")
    sync(client)
    sync(client)
    services.jobs._latest = ""  # as after a restart
    last = client.get("/sync-drive/latest").json()
    assert last["status"] == "completed" and last["finished_at"]
    assert last["progress"]["files_found"] == last["progress"]["unchanged"] == 2


def test_sound_is_ready_for_whisper(tmp_path):
    path = tmp_path / "v.mp4"
    path.write_bytes(video(seconds=4))
    sound = _sound(path)
    assert sound.dtype == "float32" and len(sound) == pytest.approx(4 * 16000, rel=0.1)


def test_other_files_do_not_wait_for_a_video(client, drive, services):
    drive.file("v", "v.mp4", video(), "video/mp4")
    drive.file("t", "a.txt", b"The office opens at nine.")
    ready = []
    hear = services.video_reader.transcriber.transcribe

    def slow(path):
        for _ in range(100):  # the text file must be stored while the video is still being read
            ready[:] = [d["file_name"] for d in client.get("/documents").json()]
            if ready:
                break
            time.sleep(0.05)
        return hear(path)

    services.video_reader.transcriber.transcribe = slow
    sync(client)
    assert ready == ["a.txt"] and len(client.get("/documents").json()) == 2
