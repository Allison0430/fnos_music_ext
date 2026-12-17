"""Verify CUE boundaries and expose a WAV track without rewriting the album."""
from __future__ import annotations

import os
import re
import struct
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CueSlice:
    source: str
    sheet: str
    sheet_fingerprint: tuple[int, int]
    file_offset: int
    start_frame: int
    frames: int
    rate: int
    channels: int
    sample_width: int

    @property
    def start_s(self) -> float:
        return self.start_frame / self.rate

    @property
    def duration_s(self) -> float:
        return self.frames / self.rate

    @property
    def data_size(self) -> int:
        return self.frames * self.channels * self.sample_width

    @property
    def size(self) -> int:
        return 44 + self.data_size + self.data_size % 2

    def open(self) -> CueReader:
        stat = os.stat(self.sheet)
        if (stat.st_size, stat.st_mtime_ns) != self.sheet_fingerprint:
            raise OSError("CUE changed")
        return CueReader(self)


class CueReader:
    """Read a virtual RIFF header and the verified byte range of the original WAV."""

    def __init__(self, clip: CueSlice):
        self.clip = clip
        frame_size = clip.channels * clip.sample_width
        self.header = struct.pack(
            "<4sI4s4sIHHIIHH4sI", b"RIFF", clip.size - 8, b"WAVE", b"fmt ",
            16, 1, clip.channels, clip.rate, clip.rate * frame_size, frame_size,
            clip.sample_width * 8, b"data", clip.data_size,
        )
        self.file = open(clip.source, "rb")
        self.position = 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def fileno(self):
        return self.file.fileno()

    def close(self):
        self.file.close()

    def seek(self, offset: int):
        self.position = offset

    def read(self, count: int) -> bytes:
        start = self.position
        end = min(start + count, self.clip.size)
        header_size = len(self.header)
        data_end = header_size + self.clip.data_size
        prefix = self.header[start:min(end, header_size)]
        audio_start = max(start, header_size)
        audio_length = max(0, min(end, data_end) - audio_start)
        data = b""
        if audio_length:
            self.file.seek(self.clip.file_offset + audio_start - header_size)
            data = self.file.read(audio_length)
            if len(data) != audio_length:
                raise OSError("CUE source truncated")
        pad = b"\0" if self.clip.data_size % 2 and start <= data_end < end else b""
        self.position = end
        return prefix + data + pad


def _fields(text: str) -> list[dict]:
    tracks = []
    performer = ""
    current = None
    file_name = ""
    for line in text.splitlines():
        if match := re.fullmatch(r'\s*FILE\s+"([^"]+)"\s+\S+\s*', line, re.I):
            file_name = match[1]
            current = None
        elif re.match(r"\s*FILE\s", line, re.I):
            file_name = ""
            current = None
        elif match := re.fullmatch(r"\s*TRACK\s+[0-9]+\s+(\S+)\s*", line, re.I):
            current = {"file": file_name, "artist": performer, "audio": match[1].upper() == "AUDIO"}
            tracks.append(current)
        elif match := re.fullmatch(r'\s*(TITLE|PERFORMER)\s+"([^"]+)"\s*', line, re.I):
            key = "title" if match[1].upper() == "TITLE" else "artist"
            if current is not None:
                current[key] = match[2]
            elif key == "artist" and not tracks:
                performer = match[2]
        elif current is not None and (match := re.fullmatch(
            r"\s*INDEX\s+01\s+([0-9]+):([0-5][0-9]):([0-7][0-9])\s*", line, re.I
        )):
            minutes, seconds, frames = map(int, match.groups())
            if frames < 75 and "start" not in current:
                current["start"] = (minutes * 60 + seconds) * 75 + frames
            else:
                current["start"] = None
    return tracks


def find_slice(source: str, matches_track, duration_s: float) -> CueSlice | None:
    """Confirm a unique PCM WAV window in sidecar sheets that name this file."""
    audio = Path(source)
    if audio.suffix.lower() != ".wav" or not 0 < duration_s <= 86400:
        return None
    try:
        sheets = sorted(p for p in audio.parent.iterdir() if p.suffix.lower() == ".cue")
        if len(sheets) > 32:
            return None
        choices = {}
        for sheet in sheets:
            if sheet.is_symlink() or not sheet.is_file():
                continue
            with sheet.open("rb") as fp:
                stat = os.fstat(fp.fileno())
                if not 0 < stat.st_size <= 256 * 1024:
                    continue
                raw = fp.read(256 * 1024 + 1)
                if len(raw) != stat.st_size:
                    continue
            for encoding in ("utf-8-sig", "gb18030", "big5", "utf-16"):
                try:
                    tracks = [t for t in _fields(raw.decode(encoding)) if t["file"] == audio.name]
                except UnicodeError:
                    continue
                for index, track in enumerate(tracks):
                    if not track["audio"] or not matches_track(track.get("title", ""), track["artist"]):
                        continue
                    start = track.get("start")
                    end = tracks[index + 1].get("start") if index + 1 < len(tracks) else None
                    if start is None or (index + 1 < len(tracks) and (end is None or end <= start)):
                        return None
                    choices[(start, end)] = (str(sheet), (stat.st_size, stat.st_mtime_ns))
        if len(choices) != 1:
            return None
        (start, end), (sheet_path, fingerprint) = next(iter(choices.items()))
        with audio.open("rb") as fp, wave.open(fp, "rb") as wav:
            rate, channels, sample_width = wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
            total = wav.getnframes()
            if rate < 1 or not 1 <= channels <= 8 or not 1 <= sample_width <= 4:
                return None
            start_frame = round(start * rate / 75)
            end_frame = total if end is None else round(end * rate / 75)
            length = end_frame - start_frame
            if not 0 <= start_frame < end_frame <= total or abs(length / rate - duration_s) > 2:
                return None
            frame_size = channels * sample_width
            wav.setpos(start_frame)
            if len(wav.readframes(1)) != frame_size:
                return None
            offset = fp.tell() - frame_size
            wav.setpos(end_frame - 1)
            if len(wav.readframes(1)) != frame_size or length * frame_size > 0xFFFFFF00:
                return None
        return CueSlice(source, sheet_path, fingerprint, offset, start_frame, length, rate, channels, sample_width)
    except (OSError, ValueError, wave.Error, EOFError):
        return None
