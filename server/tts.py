"""Local Piper text-to-speech for spoken todo titles.

Synthesis is on-demand and cached on disk by voice+text. Any failure returns
None so the caller can degrade silently; this module never raises.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path

from config_loader import config

logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parent / "tts_cache"
VOICES_DIR = Path.home() / ".local" / "share" / "piper" / "voices"
_TIMEOUT_SECONDS = 20


def _resolve_binary(cfg) -> str | None:
    configured = str(cfg.binary or "").strip()
    if configured:
        if os.access(configured, os.X_OK):
            return configured
        logger.warning(f"tts: configured piper binary not executable: {configured}")
    found = shutil.which("piper")
    if found:
        return found
    logger.warning("tts: piper binary not found")
    return None


_voice = None
_voice_lock = threading.Lock()
_voice_failed = False


def _load_voice_class():
    try:
        from piper_tts.voice import PiperVoice

        return PiperVoice
    except Exception:
        pass
    try:
        from piper.voice import PiperVoice

        return PiperVoice
    except Exception:
        pass
    from piper import PiperVoice

    return PiperVoice


def _get_voice(voice_path: Path):
    global _voice, _voice_failed
    if _voice is not None or _voice_failed:
        return _voice
    with _voice_lock:
        if _voice is not None or _voice_failed:
            return _voice
        try:
            _voice = _load_voice_class().load(str(voice_path))
        except Exception as error:
            _voice_failed = True
            logger.warning(f"tts: in-process piper unavailable, using CLI ({type(error).__name__}: {error})")
            return None
        return _voice


def _warm_synthesize(text: str, voice_path: Path, tmp_path: Path) -> bool:
    """Synthesize in-process to tmp_path; False on any failure (caller falls back to CLI)."""
    voice = _get_voice(voice_path)
    if voice is None:
        return False
    try:
        with _voice_lock:
            with wave.open(str(tmp_path), "wb") as wf:
                synth_wav = getattr(voice, "synthesize_wav", None)
                if synth_wav is not None:
                    synth_wav(text, wf)
                else:
                    voice.synthesize(text, wf)
        return tmp_path.is_file() and tmp_path.stat().st_size > 0
    except Exception as error:
        logger.warning(f"tts: in-process synth failed, using CLI ({type(error).__name__}: {error})")
        tmp_path.unlink(missing_ok=True)
        return False


def synthesize(text: str) -> Path | None:
    """Synthesize text to a cached WAV path, or None when unavailable."""
    text = (text or "").strip()
    if not text:
        return None

    cfg = config.tts
    if cfg is None or not cfg.enabled:
        logger.warning("tts: disabled (no tts config or disabled)")
        return None

    voice = str(cfg.voice or "en_US-bryce-medium").strip()
    voice_path = (VOICES_DIR / f"{voice}.onnx").expanduser()
    if not voice_path.is_file():
        logger.warning(f"tts: voice model missing: {voice_path}")
        return None

    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.warning(f"tts: cannot create cache dir ({error})")
        return None

    key = hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:16]
    final_path = CACHE_DIR / f"{key}.wav"
    if final_path.is_file() and final_path.stat().st_size > 0:
        return final_path

    tmp_path = CACHE_DIR / f".{key}.tmp.wav"

    # Warm in-process synthesis first (model loaded once); CLI fallback below.
    if _warm_synthesize(text, voice_path, tmp_path):
        try:
            os.replace(tmp_path, final_path)
        except OSError as error:
            logger.warning(f"tts: cannot cache synthesis ({error})")
            tmp_path.unlink(missing_ok=True)
            return None
        return final_path
    tmp_path.unlink(missing_ok=True)

    binary = _resolve_binary(cfg)
    if binary is None:
        return None

    try:
        result = subprocess.run(
            [binary, "-m", str(voice_path), "-f", str(tmp_path)],
            input=text,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        logger.warning("tts: piper timed out")
        tmp_path.unlink(missing_ok=True)
        return None
    except Exception as error:
        logger.warning(f"tts: piper failed ({type(error).__name__}: {error})")
        tmp_path.unlink(missing_ok=True)
        return None

    if result.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
        logger.warning(f"tts: piper exited {result.returncode}: {(result.stderr or '').strip()[:200]}")
        tmp_path.unlink(missing_ok=True)
        return None

    try:
        os.replace(tmp_path, final_path)
    except OSError as error:
        logger.warning(f"tts: cannot cache synthesis ({error})")
        tmp_path.unlink(missing_ok=True)
        return None
    return final_path


_announced: set[int] = set()
_seeded = False
_tasks: set[asyncio.Task] = set()
_muted = False


def set_muted(muted: bool) -> None:
    global _muted
    if muted != _muted:
        _muted = muted
        logger.info(f"tts: muted={muted}")


def announce_pending(todos: list[dict]) -> None:
    """Play beep+voice for newly-seen pending todos with combined score >= 0.35; seed silently on first call."""
    global _seeded
    try:
        pending = [t for t in todos if t.get("state") == "pending" and t.get("id") is not None]
        # Seed/mark the full pending set, not only score >= 0.35, so a deferred (< 0.35) todo is in _announced and never announces later.
        if not _seeded:
            for todo in pending:
                _announced.add(int(todo["id"]))
            _seeded = True
            return
        new = [t for t in pending if int(t["id"]) not in _announced]
        for todo in new:
            _announced.add(int(todo["id"]))
        # Raw combined score only (no mentions_me floor): max(intent) * urgency / 2.
        new = [t for t in new if max(t.get("needs_check") or 0, t.get("needs_solution") or 0) * (t.get("urgency") or 0) / 2 >= 0.35]
        if not new:
            return
        if _muted:
            logger.info("tts: announce_pending skipped, muted")
            return
        loop = asyncio.get_running_loop()
        for todo in new:
            task = loop.create_task(_play_alert(str(todo.get("title") or "")))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
    except Exception as error:
        logger.warning(f"tts: announce_pending failed ({type(error).__name__}: {error})")


def _beep_wav() -> Path | None:
    src = Path(__file__).resolve().parent.parent / "dashboard/public/sounds/todo.mp3"
    if not src.is_file():
        return None
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    dest = CACHE_DIR / "beep.wav"
    try:
        if dest.is_file() and dest.stat().st_mtime >= src.stat().st_mtime and dest.stat().st_size > 0:
            return dest
    except OSError:
        pass
    tmp = CACHE_DIR / ".beep.tmp.wav"
    try:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        result = subprocess.run([ffmpeg, "-y", "-i", str(src), str(tmp)], capture_output=True, timeout=20)
        if result.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            logger.warning(f"tts: beep decode failed: {(result.stderr or b'').decode('utf-8', 'replace').strip()[-200:]}")
            tmp.unlink(missing_ok=True)
            return None
        os.replace(tmp, dest)
    except Exception as error:
        logger.warning(f"tts: beep decode failed ({type(error).__name__}: {error})")
        tmp.unlink(missing_ok=True)
        return None
    return dest


# JARVIS-style polish for the alert path only (dry WAV stays cached/served):
# presence EQ, gentle chorus sheen, whisper echo, slight pitch-down,
# compression, loudness normalize. Intelligibility first.
_FX_CHAIN = (
    "highpass=f=80,"
    "equalizer=f=3000:width_type=o:width=1.5:g=3,"
    "chorus=0.5:0.6:50|60:0.35|0.3:0.25|0.4:2|3,"
    "aecho=0.8:0.6:45:0.06,"
    "rubberband=pitch=0.94,"
    "acompressor=threshold=-18dB:ratio=2:attack=5:release=80,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)


def _process_fx(wav_path: Path) -> Path:
    """Return a cached FX variant of wav_path; dry input on any failure. Never raises."""
    try:
        cfg = config.tts
        if cfg is None or not getattr(cfg, "fx", False):
            return wav_path
        fx_path = wav_path.with_name(f"{wav_path.stem}.fx.wav")
        if fx_path.is_file() and fx_path.stat().st_size > 0:
            return fx_path
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            logger.warning("tts: fx skipped, ffmpeg not found")
            return wav_path
        tmp_path = wav_path.with_name(f".{wav_path.stem}.fx.tmp.wav")
        try:
            result = subprocess.run(
                [ffmpeg, "-y", "-i", str(wav_path), "-af", _FX_CHAIN, str(tmp_path)],
                capture_output=True,
                timeout=20,
            )
            if result.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                logger.warning(
                    f"tts: fx failed ({(result.stderr or b'').decode('utf-8', 'replace').strip()[-200:]})"
                )
                tmp_path.unlink(missing_ok=True)
                return wav_path
            os.replace(tmp_path, fx_path)
        except Exception as error:
            logger.warning(f"tts: fx failed ({type(error).__name__}: {error})")
            tmp_path.unlink(missing_ok=True)
            return wav_path
        return fx_path
    except Exception as error:
        logger.warning(f"tts: fx failed ({type(error).__name__}: {error})")
        return wav_path


def _pactl_set_volume(pactl: str, index: int, volumes: list[int]) -> None:
    r = subprocess.run(
        [pactl, "set-sink-input-volume", str(index), *[str(int(v)) for v in volumes]],
        capture_output=True,
        timeout=10,
    )
    if r.returncode != 0:
        logger.warning(f"tts: pactl set-sink-input-volume {index} exited {r.returncode}: {(r.stderr or b'').decode('utf-8', 'replace').strip()[-200:]}")


def _spotify_streams(pactl: str) -> list[tuple[int, list[int]]]:
    """(index, per-channel raw volumes) for Spotify sink inputs via pactl."""
    r = subprocess.run([pactl, "-f", "json", "list", "sink-inputs"], capture_output=True, text=True, timeout=10)
    if r.returncode == 0:
        try:
            streams = []
            for entry in json.loads(r.stdout or "[]"):
                app = str((entry.get("properties") or {}).get("application.name", ""))
                if app.casefold() != "spotify":
                    continue
                vol = entry.get("volume")
                values = vol.values() if isinstance(vol, dict) else (vol or [])
                volumes = [int(v.get("value", 0)) if isinstance(v, dict) else int(v) for v in values]
                if volumes:
                    streams.append((int(entry["index"]), volumes))
            return streams
        except Exception:
            pass  # fall through to text parse
    r = subprocess.run([pactl, "list", "sink-inputs"], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        return []
    streams = []
    for block in re.split(r"(?=Sink Input #)", r.stdout or ""):
        m = re.match(r"Sink Input #(\d+)", block)
        if not m or 'application.name = "Spotify"' not in block:
            continue
        volumes = []
        for line in block.splitlines():
            if "Volume:" in line:
                volumes.extend(int(n) for n in re.findall(r":\s*(\d+)\s*/", line))
        if volumes:
            streams.append((int(m.group(1)), volumes))
    return streams


def _duck_blocking(factor: float) -> list[tuple[int, list[int]]]:
    pactl = shutil.which("pactl")
    if not pactl:
        return []
    recorded = []
    for index, volumes in _spotify_streams(pactl):
        recorded.append((index, volumes))
        _pactl_set_volume(pactl, index, [max(0, int(v * factor)) for v in volumes])
    return recorded


def _unduck_blocking(recorded: list[tuple[int, list[int]]]) -> None:
    pactl = shutil.which("pactl")
    if not pactl:
        return
    for index, volumes in recorded:
        try:
            _pactl_set_volume(pactl, index, volumes)
        except Exception as error:
            logger.warning(f"tts: unduck {index} failed ({type(error).__name__}: {error})")


_DUCK_FACTOR = 0.5


async def _duck_spotify(factor: float = _DUCK_FACTOR) -> list[tuple[int, list[int]]]:
    """Lower Spotify stream volume; returns recorded volumes to restore. Never raises."""
    try:
        cfg = config.tts
        if cfg is None or not getattr(cfg, "duck_spotify", False):
            return []
        return await asyncio.to_thread(_duck_blocking, factor)
    except Exception as error:
        logger.warning(f"tts: duck spotify failed ({type(error).__name__}: {error})")
        return []


async def _unduck(recorded: list[tuple[int, list[int]]]) -> None:
    if not recorded:
        return
    try:
        await asyncio.to_thread(_unduck_blocking, recorded)
    except Exception as error:
        logger.warning(f"tts: unduck failed ({type(error).__name__}: {error})")


_play_lock = asyncio.Lock()


async def _play_alert(title: str) -> None:
    if _muted:
        return
    try:
        cfg = config.tts
        if cfg is None or not cfg.enabled:
            return
        paplay = shutil.which("paplay")
        if paplay is None:
            logger.warning("tts: paplay not found")
            return
        sink = str(getattr(cfg, "sink", "") or "")
        sink_args = [f"--device={sink}"] if sink else []
        async with _play_lock:
            if _muted:
                return
            ducked = await _duck_spotify()
            try:
                beep = await asyncio.to_thread(_beep_wav)
                synth_task = asyncio.create_task(asyncio.to_thread(synthesize, title))
                synth_s = beep_s = fx_s = voice_s = 0.0
                if beep is not None:
                    t0 = time.monotonic()
                    r = await asyncio.to_thread(subprocess.run, [paplay, *sink_args, str(beep)], capture_output=True, timeout=60)
                    beep_s = time.monotonic() - t0
                    if r.returncode != 0:
                        logger.warning(f"tts: paplay beep exited {r.returncode}: {(r.stderr or b'').decode('utf-8', 'replace').strip()[-200:]}")
                t0 = time.monotonic()
                wav = await synth_task
                synth_s = time.monotonic() - t0
                if wav is not None:
                    t0 = time.monotonic()
                    speech_path = await asyncio.to_thread(_process_fx, wav)
                    fx_s = time.monotonic() - t0
                    t0 = time.monotonic()
                    r = await asyncio.to_thread(subprocess.run, [paplay, *sink_args, str(speech_path)], capture_output=True, timeout=60)
                    voice_s = time.monotonic() - t0
                    if r.returncode != 0:
                        logger.warning(f"tts: paplay exited {r.returncode}: {(r.stderr or b'').decode('utf-8', 'replace').strip()[-200:]}")
                logger.info(
                    f"tts: alert timing synth={synth_s:.2f}s beep={beep_s:.2f}s fx={fx_s:.2f}s voice={voice_s:.2f}s duck={len(ducked)} title={title[:40]}"
                )
            finally:
                await _unduck(ducked)
    except Exception as error:
        logger.warning(f"tts: alert playback failed ({type(error).__name__}: {error})")
