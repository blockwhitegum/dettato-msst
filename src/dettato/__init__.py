"""Dettato: multi-instrument audio-to-MIDI transcription by KobiMusic.

    >>> import dettato
    >>> result = dettato.transcribe("song.mp3")
    >>> result.save_midi("song.mid")
"""
from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .pipeline import Dettato, Track, Transcription, transcribe

__version__ = "2.0.0"
__all__ = ["Dettato", "Track", "Transcription", "transcribe", "__version__"]


def __getattr__(name):
    if name in __all__:
        value = getattr(import_module(".pipeline", __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))
