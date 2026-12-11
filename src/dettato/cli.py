"""Transcribe files and folders to MIDI and JSON."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from .audio import EXTENSIONS


def gather(inputs):
    out = []
    for p in inputs:
        if os.path.isdir(p):
            for root, _, files in sorted(os.walk(p)):
                for f in sorted(files):
                    if f.lower().endswith(EXTENSIONS):
                        full = os.path.join(root, f)
                        out.append((os.path.splitext(os.path.relpath(full, p))[0], full))
        else:
            out.append((os.path.splitext(os.path.basename(p))[0], p))
    return out


def write_outputs(result, base):
    midi = Path(f"{base}.mid")
    result.save_midi(str(midi))
    with Path(f"{base}.json").open("w", encoding="utf-8") as handle:
        json.dump(result.summary(), handle, indent=1)
    return midi


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dettato", description="Audio to multi-track MIDI.")
    ap.add_argument("inputs", nargs="+", help="audio files or folders")
    ap.add_argument("-o", "--out", default="dettato_out", help="output folder (default: dettato_out)")
    ap.add_argument("--device", default=None, help="cuda, cpu, cuda:1, ... (default: cuda if available)")
    a = ap.parse_args(argv)
    songs = gather(a.inputs)
    if not songs:
        sys.exit("no audio files found")
    from .pipeline import Dettato

    print("Loading dettato models...", flush=True)
    model = Dettato.from_pretrained(a.device)
    print(f"dettato: {len(songs)} file(s) on {model.device}", flush=True)
    labels = {
        "audio": "Reading audio",
        "tuning": "Estimating tuning",
        "repair": "Refining notes",
        "grouping": "Grouping instruments",
        "drums": "Transcribing drums",
    }
    failed = 0
    for index, (name, path) in enumerate(songs, 1):
        t0 = time.monotonic()
        print(f"[{index}/{len(songs)}] {path}", flush=True)
        last_bucket = -1

        def report(stage, completed, total):
            nonlocal last_bucket
            if not total:
                print(f"  {labels[stage]}...", flush=True)
                return
            bucket = 10 * completed // total
            if bucket > last_bucket:
                last_bucket = bucket
                print(f"  Detecting notes: {completed}/{total} windows ({100 * completed // total}%)", flush=True)

        try:
            result = model.transcribe(path, progress=report)
            print("  Writing MIDI and JSON...", flush=True)
            midi = write_outputs(result, Path(a.out) / name)
        except Exception as error:
            failed += 1
            print(f"FAILED {path}: {error!r}", flush=True)
            continue
        tracks = ", ".join(f"{track.name} ({len(track.notes)})" for track in result.tracks)
        elapsed = time.monotonic() - t0
        print(f"{name}: {result.seconds:.0f} s in {elapsed:.0f} s -> {midi}: {tracks}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
