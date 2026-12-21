# -*- coding: utf-8 -*-
"""声行 ASR 音频诊断：声学统计 + small/medium 同音频识别对照。

示例：
  python analyze_audio.py --stats-only real.wav
  python analyze_audio.py --models small,medium real.webm
  python analyze_audio.py --guard --models medium --save-decoded decoded real.wav

只做只读分析，不修改项目代码；模型目录必须已存在。
"""
import argparse
import glob
import json
import os
import shutil
import sys
import wave

import numpy as np

DEFAULT_BACKEND = r"D:\timeplay\TimePlay\calendar_backend"
SR = 16000


def ensure_ffmpeg():
    if shutil.which("ffmpeg"):
        return
    pattern = os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin",
    )
    for bin_dir in sorted(glob.glob(pattern), reverse=True):
        if os.path.isfile(os.path.join(bin_dir, "ffmpeg.exe")):
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
            return


def load_audio(path, to_pcm):
    raw = open(path, "rb").read()
    pcm = to_pcm(raw)
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    return raw, pcm, x


def acoustics(x):
    if x.size == 0:
        return {"duration_s": 0, "error": "empty audio"}
    frame = int(SR * 0.02)
    n = x.size // frame
    peak = float(np.max(np.abs(x)))
    if n == 0:
        rms = float(np.sqrt(np.mean(x * x) + 1e-12))
        return {"duration_s": round(x.size / SR, 2), "peak_dbfs": db(peak),
                "rms_dbfs": db(rms), "noise_floor_p10_dbfs": db(rms)}
    frames = x[:n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    db_frame = 20 * np.log10(rms + 1e-9)
    noise = float(np.percentile(db_frame, 10))
    active = float(np.percentile(db_frame, 90))

    nfft = 512
    m = x.size // nfft
    centroid = hi4k = low300 = None
    if m > 0:
        spec = np.abs(np.fft.rfft(x[:m * nfft].reshape(m, nfft) * np.hanning(nfft), axis=1)) ** 2
        energy = spec.sum(axis=1)
        keep = energy > np.percentile(energy, 60)
        if keep.any():
            avg = spec[keep].mean(axis=0) + 1e-12
            freqs = np.fft.rfftfreq(nfft, 1 / SR)
            centroid = round(float((freqs * avg).sum() / avg.sum()))
            hi4k = round(float(avg[freqs >= 4000].sum() / avg.sum()), 3)
            low300 = round(float(avg[freqs <= 300].sum() / avg.sum()), 3)

    return {
        "duration_s": round(x.size / SR, 2),
        "peak_dbfs": round(db(peak), 1),
        "rms_dbfs": round(db(float(np.sqrt(np.mean(x * x) + 1e-12))), 1),
        "active_p90_dbfs": round(active, 1),
        "noise_floor_p10_dbfs": round(noise, 1),
        "snr_p90_minus_p10_db": round(active - noise, 1),
        "clipped_ratio": round(float(np.mean(np.abs(x) >= 0.985)), 5),
        "centroid_hz": centroid,
        "ratio_gt4k": hi4k,
        "ratio_lt300": low300,
    }


def db(v):
    return 20 * np.log10(float(v) + 1e-9)


def save_wav(path, pcm):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm)


def model_refs(wa, names):
    medium = os.path.join(wa.MODELS_DIR, "faster-whisper-medium")
    available = {"small": wa.WHISPER_MODEL_PATH, "medium": medium}
    for name in names:
        name = name.strip().lower()
        if name not in available:
            raise SystemExit(f"unknown model {name}; choose small,medium")
        ref = available[name]
        if not os.path.isdir(ref):
            print(f"SKIP {name}: model dir not found {ref}")
            continue
        yield name, ref


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--backend", default=DEFAULT_BACKEND)
    ap.add_argument("--stats-only", action="store_true")
    ap.add_argument("--models", default="small,medium")
    ap.add_argument("--guard", action="store_true",
                    help="use production VAD pre-trimming before model comparison")
    ap.add_argument("--save-decoded", help="directory for 16k PCM WAV files")
    args = ap.parse_args()

    ensure_ffmpeg()
    sys.path.insert(0, args.backend)
    os.chdir(args.backend)
    from dotenv import load_dotenv
    load_dotenv(os.path.join(args.backend, ".env"))
    from cloud_asr import _to_pcm
    import whisper_asr as wa

    rows = []
    for path in args.files:
        raw, pcm, x = load_audio(path, _to_pcm)
        stats = acoustics(x)
        print("\n" + "=" * 78)
        print("FILE:", path)
        print("INPUT_BYTES:", len(raw), "PCM_BYTES:", len(pcm))
        print("ACOUSTIC:", json.dumps(stats, ensure_ascii=False))
        if args.save_decoded:
            out = os.path.join(args.save_decoded,
                               os.path.splitext(os.path.basename(path))[0] + "_16k.wav")
            save_wav(out, pcm)
            print("DECODED:", out)
        rows.append((path, x))

    if args.stats_only:
        return

    from faster_whisper import WhisperModel
    for name, ref in model_refs(wa, args.models.split(",")):
        print("\n" + "-" * 78)
        print("MODEL:", name, ref)
        model = WhisperModel(ref, device=wa.WHISPER_DEVICE,
                             compute_type=wa.WHISPER_COMPUTE_TYPE)
        for path, x in rows:
            audio = x
            extra = {}
            if args.guard:
                audio, speech, detected, _ = wa._trim_by_vad(x)
                print(f"  VAD: detected={detected} speech={speech:.2f}s "
                      f"sent={len(audio) / SR:.2f}s")
                if detected is False and len(x) / SR >= wa._VAD_MIN_AUDIO_S:
                    print(f"  [{os.path.basename(path)}] REJECT no_speech_vad")
                    continue
                extra["vad_filter"] = False
            import time
            t0 = time.perf_counter()
            segs, info = model.transcribe(
                audio, language=wa.WHISPER_LANGUAGE, beam_size=5,
                temperature=0, max_new_tokens=wa._decode_token_limit(len(audio) / SR),
                condition_on_previous_text=False,
                initial_prompt=wa.WHISPER_INITIAL_PROMPT.strip() or wa._DEFAULT_INITIAL_PROMPT,
                hotwords=wa.WHISPER_HOTWORDS.strip() or wa._DEFAULT_HOTWORDS,
                **extra,
            )
            details = []
            for s in segs:
                details.append({
                    "text": s.text.strip(),
                    "nsp": round(float(s.no_speech_prob), 3),
                    "alp": round(float(s.avg_logprob), 3),
                    "cr": round(float(s.compression_ratio), 2),
                })
            print(f"  [{os.path.basename(path)}] {time.perf_counter() - t0:.1f}s "
                  f"lang={getattr(info, 'language_probability', 0):.2f} {details}")
        del model


if __name__ == "__main__":
    main()
