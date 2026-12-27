# helper/ai_language_detector.py

import asyncio
import os
import logging
import platform
import tempfile
import psutil

from helper.media_tools import lang_name, run

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_optimal_hardware_config():
    """Detects system hardware and returns the best Faster-Whisper configuration."""
    
    config = {
        "model_size": "base",
        "device": "cpu",
        "compute_type": "int8",
        "threads": 2,
        "env_name": "Unknown"
    }

    # 1. Check for GPU (CUDA)
    has_gpu = False
    try:
        import ctranslate2
        # If there is at least 1 CUDA device, we can use the GPU
        if ctranslate2.get_cuda_device_count() > 0:
            has_gpu = True
    except Exception:
        pass

    # 2. Check System RAM (in GB)
    total_ram_gb = 2.0  # Default assumption
    try:
        total_ram_gb = psutil.virtual_memory().total / (1024 ** 3)
    except ImportError:
        # Fallback for Linux environments (Heroku, Koyeb, Colab) if psutil is not installed
        if hasattr(os, 'sysconf'):
            try:
                ram_bytes = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
                total_ram_gb = ram_bytes / (1024 ** 3)
            except Exception:
                pass

    # 3. Check CPU Cores
    cpu_cores = os.cpu_count() or 2

    # --- DECISION LOGIC ---
    if has_gpu:
        config["env_name"] = "🚀 GPU Environment (Colab/Local PC)"
        config["device"] = "cuda"
        config["compute_type"] = "float16" # Lightning fast on GPU
        config["model_size"] = "small"     # Small/Medium is highly accurate for Indian languages
        config["threads"] = max(2, cpu_cores - 1)
        
    else:
        # CPU Only Environments
        config["device"] = "cpu"
        config["compute_type"] = "int8" # Int8 is best and fastest for CPU
        
        # Free Tier / Low Spec (Heroku, Koyeb Free, < 2GB RAM)
        if total_ram_gb <= 2.0 or os.environ.get("DYNO") or os.environ.get("KOYEB_SERVICE_ID"):
            config["env_name"] = "☁️ Low-RAM Cloud (Heroku/Koyeb Free)"
            config["model_size"] = "base"
            config["threads"] = 2
            
        # Standard Laptop / Medium Server (2GB - 8GB RAM)
        elif total_ram_gb <= 8.0:
            config["env_name"] = "💻 Standard CPU Environment"
            config["model_size"] = "base" 
            config["threads"] = max(2, cpu_cores // 2)
            
        # High-End CPU Server / Beefy Laptop (> 8GB RAM)
        else:
            config["env_name"] = "🖥️ High-RAM CPU Server"
            config["model_size"] = "small" # Safe to load smarter models
            config["threads"] = max(2, cpu_cores - 2)

    return config

# --- LAZY MODEL LOADING ---
# The model needs ~0.5-1GB of RAM and takes a while to load, so it is only loaded the first
# time language detection is actually used, not when the bot starts.
_model = None
_model_failed = False


def get_model():
    global _model, _model_failed
    if _model is not None or _model_failed:
        return _model
    from faster_whisper import WhisperModel
    hw_config = get_optimal_hardware_config()
    print(f"\n{hw_config['env_name']}")
    print(f"⚡ Loading Faster-Whisper [{hw_config['model_size']}] on [{hw_config['device'].upper()}] (Threads: {hw_config['threads']}, Compute: {hw_config['compute_type']})...\n")
    try:
        _model = WhisperModel(
            hw_config["model_size"],
            device=hw_config["device"],
            compute_type=hw_config["compute_type"],
            cpu_threads=hw_config["threads"]
        )
        print("✅ Faster-Whisper model loaded successfully!")
    except ValueError as e:
        # Graceful Fallback if GPU is detected but drivers are missing/corrupted
        if "cuda" in str(e).lower() or "gpu" in str(e).lower():
            print("⚠️ GPU drivers missing or failed! Falling back to safe CPU mode...")
            _model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2)
            print("✅ Faster-Whisper model loaded successfully on CPU!")
        else:
            logger.exception("The AI model could not be loaded")
            _model_failed = True
    except Exception:
        logger.exception("The AI model could not be loaded")
        _model_failed = True
    return _model


async def ai_detect_languages(source, info):
    """The spoken language of each audio track as (language, probability), or None when no clear speech was found.
    source: a file or a link. info: probe() of it."""
    model = await asyncio.to_thread(get_model)  # load off the event loop
    if not model:
        raise RuntimeError("The AI model could not be loaded")
    tracks = sum(s["type"] == "audio" for s in info["streams"])
    # Samples from different places, to hit dialogue and not only songs or silent scenes
    places = (.15, .35, .45, .55, .75, .85) if info["duration"] > 600 else (.3, .6) if info["duration"] > 60 else (0,)
    seconds = 10 if len(places) > 1 else 30
    sound = [b""] * tracks
    with tempfile.TemporaryDirectory() as folder:
        for i, place in enumerate(places):
            # ffmpeg reads the sound (16 kHz, one channel), because faster-whisper's own reader fails with the newest PyAV
            cmd = ["ffmpeg", "-v", "error", "-ss", str(int(info["duration"] * place)), "-i", source]
            for n in range(tracks):
                cmd += ["-map", f"0:a:{n}", "-t", str(seconds), "-ac", "1", "-ar", "16000", "-f", "s16le",
                        f"{folder}/{i}_{n}"]
            _, _, err = await run(cmd, timeout=180)
            for n in range(tracks):
                if os.path.exists(f"{folder}/{i}_{n}"):
                    with open(f"{folder}/{i}_{n}", "rb") as f:
                        sound[n] += f.read()
    if not any(sound):
        logger.error("ffmpeg could not read the sound: %s", err.decode(errors="ignore")[-500:])
        raise RuntimeError("The sound could not be read")
    return [await asyncio.to_thread(_listen, model, track) for track in sound]


def _listen(model, sound):
    import numpy as np
    audio = np.frombuffer(sound, np.int16).astype(np.float32) / 32768
    code, probability, chances = model.detect_language(audio, vad_filter=True, language_detection_segments=2)
    chances = dict(chances)
    if code in ("hi", "ur") and chances["hi"] > 0.1:  # they sound the same to the AI
        code, probability = "hi", chances["hi"] + chances["ur"]
    print(f"✅ Detected: {code} ({probability:.2f})")
    return (lang_name(code), probability) if probability >= 0.5 else None  # music and silence stay below
