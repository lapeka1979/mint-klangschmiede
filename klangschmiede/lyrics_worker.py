"""Entry point executed inside the optional Whisper virtual environment."""
import json
import os
import sys
from pathlib import Path


def main():
    source, model_name, language, cache, destination, offline = sys.argv[1:]
    from faster_whisper import WhisperModel

    print("KI-Modell wird geladen …", flush=True)
    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                         cpu_threads=max(1, min(8, os.cpu_count() or 2)),
                         download_root=cache, local_files_only=offline == "1")
    print("Gesang wird erkannt …", flush=True)
    segments, info = model.transcribe(
        source, language=None if language == "auto" else language,
        task="transcribe", beam_size=5, condition_on_previous_text=False,
        vad_filter=False, word_timestamps=False,
    )
    lines = []
    for segment in segments:
        if segment.text.strip():
            lines.append(dict(start=segment.start, end=segment.end,
                              text=segment.text.strip(), avg_logprob=segment.avg_logprob,
                              no_speech_prob=segment.no_speech_prob))
        print(f"Erkannt bis {segment.end:.0f} s", flush=True)
    Path(destination).write_text(json.dumps({"language": info.language, "segments": lines},
                                            ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
