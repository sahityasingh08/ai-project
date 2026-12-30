"""Video recordings: speech becomes text with Whisper, and a few frames are described like images.

Everything runs on this computer. Each chunk keeps the second it starts at, so an answer can
point to the right moment.
"""

import hashlib
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageChops, ImageStat

from ..embedding.embedder import ModelError
from .document_processor import INJECTION, Chunk, Document
from .extract import UnreadableFile
from .images import Picture, to_jpeg

VIDEO_TYPES = {
    f"video/{kind}"
    for kind in ("mp4", "quicktime", "webm", "x-matroska", "x-msvideo", "mpeg", "x-m4v", "3gpp")
}
SECONDS_PER_FRAME = 15
SPEECH_WORDS = 30  # per chunk: about 12 seconds of talking, so an answer starts close to it
SCENE_WORDS = 180


def clock(seconds: float) -> str:
    minutes, s = divmod(int(seconds), 60)
    hours, m = divmod(minutes, 60)
    return f"{hours}:{m:02}:{s:02}" if hours else f"{m}:{s:02}"


class Transcriber:
    """Loaded on first use; the model is downloaded once."""

    def __init__(self, model: str):
        self.model = model
        self._whisper = None

    def transcribe(self, path: Path) -> dict:
        try:
            if self._whisper is None:
                from faster_whisper import WhisperModel

                self._whisper = WhisperModel(self.model, device="cpu", compute_type="int8")
        except Exception as e:
            raise ModelError(f"Speech model {self.model} could not be loaded") from e
        sound = _sound(path)
        if not len(sound):
            return {"language": "", "lines": []}
        # Without the voice filter, Whisper invents sentences for silence and music
        segments, info = self._whisper.transcribe(sound, vad_filter=True)
        lines = [[round(s.start, 1), round(s.end, 1), s.text.strip()] for s in segments]
        return {"language": info.language if lines else "", "lines": [x for x in lines if x[2]]}


def _sound(path: Path) -> np.ndarray:
    """The sound as Whisper wants it: one channel, 16,000 samples a second, from -1 to 1."""
    to_mono = av.AudioResampler(format="s16", layout="mono", rate=16000)
    parts, length = [], 0

    def add(samples):
        nonlocal length
        parts.append(samples)
        length += len(samples)

    with av.open(str(path)) as video:
        begins = (video.start_time or 0) / av.time_base
        for frame in video.decode(audio=0):
            if frame.time is not None:
                # Silence for a gap, so that every sentence keeps its time in the video
                gap = int((frame.time - begins) * 16000) - length
                if gap > 1600:
                    add(np.zeros(gap, "int16"))
            for out in to_mono.resample(frame):
                add(out.to_ndarray().reshape(-1))
        for out in to_mono.resample(None):
            add(out.to_ndarray().reshape(-1))
    return np.concatenate(parts or [np.zeros(0, "int16")]).astype("float32") / 32768


class VideoReader:
    def __init__(self, transcriber, image_reader, cache, max_frames: int):
        self.transcriber, self.image_reader = transcriber, image_reader
        self.cache, self.max_frames = cache, max_frames
        self.one_at_a_time = threading.Lock()  # videos are big and transcribing uses every core

    def read(self, path: Path, name: str) -> tuple[Document, dict, Image.Image | None]:
        """The searchable text, the facts to show, and a picture for the file list."""
        duration, has_sound, frames = _look(path, self.max_frames)
        # Speech runs on the processor and the vision model on the graphics chip, so do both at
        # once. Two frames at a time: one is scanned for text while the model looks at the next.
        with ThreadPoolExecutor(1) as ears, ThreadPoolExecutor(2) as eyes:
            hearing = ears.submit(self._speech, path) if has_sound else None
            scenes = list(eyes.map(self._scene, frames))
            speech = hearing.result() if hearing else {"language": "", "lines": []}
        if not scenes and not speech["lines"]:
            raise UnreadableFile("Video has no picture and no speech")
        about = {
            "duration": round(duration, 1),
            "language": speech["language"],
            "transcript": speech["lines"],
            "scenes": [{"time": round(t, 1), "description": a["description"]} for t, a in scenes],
        }
        poster = frames[0][1] if frames else None
        return _document(name, duration, speech["lines"], scenes), about, poster

    def _scene(self, frame):
        second, pixels = frame
        sha = hashlib.sha256(pixels.tobytes()).hexdigest()
        return second, self.image_reader.describe(Picture(pixels, *pixels.size, sha, {}), quick=True)

    def _speech(self, path: Path) -> dict:
        with path.open("rb") as file:
            sha = hashlib.file_digest(file, "sha256").hexdigest()
        key = f"speech-2:{self.transcriber.model}:{sha}"
        found = self.cache.get_json(key)
        if found is None:
            try:
                found = self.transcriber.transcribe(path)
            except av.error.FFmpegError as e:
                raise UnreadableFile("The sound of the video is damaged") from e
            self.cache.set_json(key, found)
        return found


def _look(path: Path, max_frames: int):
    """Length, whether there is sound, and frames spread over the video that differ visibly."""
    try:
        with av.open(str(path)) as video:
            has_sound = bool(video.streams.audio)
            duration = (video.duration or 0) / av.time_base or _measure(video)
            if not video.streams.video:
                return duration, has_sound, []
            stream = video.streams.video[0]
            count = min(max_frames, max(1, math.ceil(duration / SECONDS_PER_FRAME)))
            frames = []
            for i in range(count):
                pixels = _frame(video, stream, (i + 0.5) * duration / count)
                if pixels and not (frames and _alike(frames[-1][1], pixels)):
                    frames.append(((i + 0.5) * duration / count, pixels))
            return duration, has_sound, frames
    except (av.error.FFmpegError, ValueError) as e:
        raise UnreadableFile("Video is damaged") from e


def _measure(video) -> float:
    """Recordings made in a browser often do not state their length."""
    ends = [float(p.pts * p.time_base) for p in video.demux() if p.pts is not None]
    video.seek(0)
    return max(ends, default=0.0)


def _frame(video, stream, second: float) -> Image.Image | None:
    offset = float((stream.start_time or 0) * stream.time_base)  # not every file starts at 0
    last = None
    for back in (0, 10, second):  # some formats jump into the middle of a picture group
        start = max(0.0, second - back) + offset
        video.seek(int(start * av.time_base))
        for frame in video.decode(stream):
            if last is None and not frame.key_frame:
                if frame.time is not None and frame.time > second + offset:
                    break
                continue  # incomplete until the first key frame
            if last is not None and frame.time is not None and frame.time > second + offset:
                break
            last = frame
        if last is not None:
            break
    if last is None:
        return None
    pixels = last.to_image()
    turn = getattr(last, "rotation", 0)  # phones store portrait videos lying on their side
    return pixels.rotate(turn, expand=True) if turn else pixels


def _alike(a: Image.Image, b: Image.Image) -> bool:
    small = [p.convert("L").resize((64, 64)) for p in (a, b)]
    return ImageStat.Stat(ImageChops.difference(*small)).mean[0] < 2


def _document(name: str, duration: float, lines, scenes) -> Document:
    title = Path(name).stem.replace("_", " ")
    chunks, removed = [], False

    def add(start, section, text):
        nonlocal removed
        if INJECTION.search(text):
            removed = True
            return
        path = f"{title} (video) > {section}" if section else f"{title} (video)"
        chunks.append(Chunk(f"{path}\n{text}", section, int(start)))

    shown = " ".join(a["description"] for _, a in scenes).split()[:SCENE_WORDS]
    said = " ".join(text for _, _, text in lines).split()[: SCENE_WORDS // 2]
    overview = [f"Video recording, {clock(duration)} long."]
    if shown:
        overview.append(f"It shows: {' '.join(shown)}")
    if said:
        overview.append(f"It begins with: {' '.join(said)}")
    add(0, "", "\n".join(overview))

    group = []
    for line in [*lines, None]:
        if group and (line is None or sum(len(x[2].split()) for x in group) >= SPEECH_WORDS):
            start, end = group[0][0], group[-1][1]
            add(start, f"{clock(start)} to {clock(end)}", "Said: " + " ".join(x[2] for x in group))
            group = []
        if line:
            group.append(line)
    for second, about in scenes:
        text = f"On screen: {about['description']} {about['details']}\nText on screen: {about['ocr_text']}"
        words = text.split(" ")
        add(second, f"at {clock(second)}", " ".join(words[: SCENE_WORDS * 2]))

    warnings = ["Removed text that tried to give instructions to the AI"] if removed else []
    if not chunks:
        raise UnreadableFile("No usable text found in the video")
    return Document(title=title, chunks=chunks, warnings=warnings)


def poster_jpeg(pixels: Image.Image) -> bytes:
    return to_jpeg(pixels, 1280)
