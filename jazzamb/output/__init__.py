# -*- coding: utf-8 -*-
"""音频输出层：声卡显式锁定、NoteEvent → MIDI → WAV、精确裁尾。"""
from .audio import AudioOutput, open_output, resolve_output_device
from .render import RenderResult, generate_segment, render_note_events, render_segment

__all__ = [
    "AudioOutput", "open_output", "resolve_output_device",
    "RenderResult", "generate_segment", "render_note_events", "render_segment",
]
