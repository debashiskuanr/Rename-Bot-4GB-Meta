"""What TinyASR hears in single parts of sound. It runs as a program of its own (see helper/tiny_language.py), so that an
error in the library can't stop the bot, and its memory is free again afterwards.

    python3 hear.py            says whether it works on this machine
    python3 hear.py FILE ...   prints {file: [seconds of speech, {language: chance}]}

The files are raw sound: 16 kHz, one channel, 32-bit floats."""
import ctypes as C
import json
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RATE = 16000


def read(name):
    with open(os.path.join(HERE, name), "rb") as f:
        return f.read()


def load():
    """(library, model, [language codes])"""
    system = platform.system().lower()
    path = os.path.join(HERE, f"tinyasr-{system}-{platform.machine().lower()}.{'dll' if system == 'windows' else 'so'}")
    if not os.path.exists(path):
        sys.exit(f"TinyASR is not built for this machine ({system}, {platform.machine()})")
    lib, floats = C.CDLL(path), C.POINTER(C.c_float)
    lib.tinylid_load.restype, lib.tinylid_load.argtypes = C.c_void_p, [C.c_char_p, C.c_size_t]
    lib.tinylid_set_vad.argtypes = [C.c_void_p, C.c_char_p, C.c_size_t]
    lib.tinylid_num_languages.argtypes = [C.c_void_p]
    lib.tinylid_language.restype, lib.tinylid_language.argtypes = C.c_char_p, [C.c_void_p, C.c_uint32]
    lib.tinylid_speech.restype, lib.tinylid_speech.argtypes = C.c_int64, [C.c_void_p, floats, C.c_size_t, floats]
    lib.tinylid_predict.argtypes = [C.c_void_p, floats, C.c_size_t, C.c_uint32, C.c_int32, floats]
    data, vad = read("tinylid.bin"), read("silero_vad.onnx")
    model = lib.tinylid_load(data, len(data))
    if not model or lib.tinylid_set_vad(model, vad, len(vad)):
        sys.exit("TinyASR could not read its model files")
    return lib, model, [lib.tinylid_language(model, i).decode() for i in range(lib.tinylid_num_languages(model))]


def hear(lib, model, codes, path):
    with open(path, "rb") as f:
        data = f.read()
    count = len(data) // 4
    sound, speech, chances = (C.c_float * count).from_buffer_copy(data[:count * 4]), (C.c_float * count)(), (C.c_float * len(codes))()
    found = lib.tinylid_speech(model, sound, count, speech) if count else 0  # music, noise and silence are left out
    if found < RATE or lib.tinylid_predict(model, speech, found, RATE, 0, chances):
        return [0, {}]
    return [round(found / RATE, 1), {code: round(chance, 4) for code, chance in zip(codes, chances) if chance > .002}]


if __name__ == "__main__":
    tiny = load()
    if len(sys.argv) > 1:
        print(json.dumps({path: hear(*tiny, path) for path in sys.argv[1:]}))
    else:
        print(f"TinyASR works here, it knows {len(set(tiny[2]) - {'other'})} languages")
