"""Run the local MSST-GUI 乐器分离 preset with Dettato's PyTorch runtime."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr
import torch
import yaml
from ml_collections import ConfigDict

from ._msst.bs_roformer import BSRoformer
from ._msst.demix import demix
from .audio import FFMPEG_FLAGS

MODEL_CONFIGS = {
    "logic_roformer.pt": "logic_pro_config_v1.yaml",
    "bs_roformer_karaoke_frazer_becruily.ckpt": "config_karaoke_frazer_becruily.yaml",
}


def _read_stereo(path, rate):
    try:
        samples, source_rate = sf.read(path, dtype="float32", always_2d=True)
        if samples.shape[1] == 1:
            samples = np.repeat(samples, 2, axis=1)
        if samples.shape[1] == 2:
            if source_rate != rate:
                samples = soxr.resample(samples, source_rate, rate, quality="HQ")
            return samples.T
    except sf.LibsndfileError:
        pass

    command = ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0",
               "-ac", "2", "-ar", str(rate), "-f", "f32le", "-"]
    result = subprocess.run(command, capture_output=True, creationflags=FFMPEG_FLAGS)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", errors="replace").strip() or "FFmpeg 无法读取音频")
    return np.frombuffer(result.stdout, dtype="<f4").reshape(-1, 2).T.copy()


class InstrumentSeparation:
    def __init__(self, device: str):
        default = Path(__file__).resolve().parents[2] / "msst"
        self.root = Path(os.environ.get("DETTATO_MSST", default))
        preset_path = self.root / "preset.json"
        preset = json.loads(preset_path.read_text(encoding="utf-8-sig"))
        self.name = preset["preset_name"]
        if any(preset[key] for key in ("if_fast", "use_tta", "reverb_model_name", "other_model_name")):
            raise ValueError("乐器分离预设的步骤或设置已更改")
        self.device = torch.device("cpu" if preset["force_cpu"] else device)
        self.models = []
        for key in ("vocal_model_name", "kara_model_name"):
            checkpoint = preset[key]
            config_path = self.root / "configs" / MODEL_CONFIGS[checkpoint]
            config = ConfigDict(yaml.load(config_path.read_text(encoding="utf-8"), Loader=yaml.FullLoader))
            model = BSRoformer(**dict(config.model))
            state = torch.load(self.root / checkpoint, map_location="cpu", weights_only=True)
            for wrapper in ("state", "state_dict", "model_state_dict"):
                if wrapper in state:
                    state = state[wrapper]
            model.load_state_dict(state)
            self.models.append((model.eval(), config))
        self.rate = self.models[0][1].audio.sample_rate
        if self.rate != self.models[1][1].audio.sample_rate:
            raise ValueError("乐器与主唱分离模型的采样率不同")

    def _run(self, stage, model_and_config, audio, progress):
        model, config = model_and_config
        progress(stage, 0, 0)
        try:
            model.to(self.device)
            return demix(config, model, audio, self.device, model_type="bs_roformer",
                         progress=lambda done, total: progress(stage, done, total))
        finally:
            if self.device.type == "cuda":
                model.cpu()
                torch.cuda.empty_cache()

    def separate(self, source, progress):
        progress("audio", 0, 0)
        mix = _read_stereo(source, self.rate)
        if not mix.size:
            raise ValueError("音频为空")
        stems = self._run("separate_instruments", self.models[0], mix, progress)
        stems["instrumental"] = mix - stems["vocals"]
        lead = self._run("separate_vocals", self.models[1], stems["vocals"], progress)["Vocals"]
        stems["lead_vocals"] = lead
        stems["backing_vocals"] = stems["vocals"] - lead
        return stems


def write_stems(stems, rate, output):
    for name, samples in stems.items():
        sf.write(output / f"{name}.wav", samples.T, rate, subtype="FLOAT")


PITCHED_STEMS = ("bass", "guitar", "piano", "other", "lead_vocals", "backing_vocals")


def transcribe_stems(model, source, stems, rate, progress):
    from .audio import Audio
    from .pipeline import Transcription

    tracks = []
    stem_info = {}
    for name in PITCHED_STEMS:
        def report(stage, done, total):
            progress(f"{stage}:{name}", done, total)

        vocal_or_instrument = stems[name].mean(axis=0, dtype=np.float32)
        result = model.transcribe(vocal_or_instrument, rate, progress=report, include_drums=False)
        for track in result.tracks:
            track.name = f"{name} / {track.name}"
        tracks.extend(result.tracks)
        stem_info[name] = result.info

    drum_audio = Audio(stems["drums"].mean(axis=0, dtype=np.float32), rate)
    track, info = model.detect_drums(drum_audio, progress)
    if track is not None:
        tracks.append(track)
    return Transcription(str(source), drum_audio.seconds, tracks, {"drums": info, "msst_stems": stem_info})
