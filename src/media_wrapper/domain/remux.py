"""Output containers offered by the application."""
from enum import Enum


class Container(str, Enum):
    MATROSKA = 'matroska'
    MP4 = 'mp4'
    MOV = 'mov'
    WEBM = 'webm'
    WAV = 'wav'
    FLAC = 'flac'
    M4A = 'm4a'
    MP3 = 'mp3'
    OPUS = 'opus'
