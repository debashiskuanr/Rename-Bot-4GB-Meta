"""What TinyASR hears in parts of sound. It runs as a program of its own (see helper/tiny_language.py), so that an error in
the library can't stop the bot, and its memory is free again afterwards.

    python3 hear.py                        says whether it works on this machine
    python3 hear.py more|last FOLDER ...   prints {folder: [[seconds of speech, {language: chance}], ...]}

A folder has the parts of one audio track, raw sound in 16 kHz, one channel, 32-bit floats. Their speech is joined, so that
TinyASR always gets the most it can hear at once. What is left over waits in FOLDER.rest for the next parts; with "last" it
is heard too."""
import ctypes as C
import json
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RATE = 16000
FULL = 30 * RATE * 4  # bytes of sound that TinyASR can hear at once, it ignores the rest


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


def floats(data):
    return (C.c_float * (len(data) // 4)).from_buffer_copy(data[:len(data) // 4 * 4])


def speech(lib, model, path):
    """The sound without music, noise and silence"""
    with open(path, "rb") as f:
        sound = floats(f.read())
    out = (C.c_float * len(sound))()
    found = lib.tinylid_speech(model, sound, len(sound), out) if len(sound) else 0
    return bytes(out)[:max(0, found) * 4]


def language(lib, model, codes, data):
    sound, chances = floats(data), (C.c_float * len(codes))()
    if len(sound) < RATE or lib.tinylid_predict(model, sound, len(sound), RATE, 0, chances):
        return [0, {}]
    return [round(len(sound) / RATE, 1), {code: round(chance, 4) for code, chance in zip(codes, chances) if chance > .002}]


def hear(lib, model, codes, folder, last):
    data, rest = b"", folder + ".rest"
    if os.path.exists(rest):
        with open(rest, "rb") as f:
            data = f.read()
    for name in sorted(os.listdir(folder)):
        data += speech(lib, model, os.path.join(folder, name))
    full = len(data) if last else len(data) // FULL * FULL
    with open(rest, "wb") as f:
        f.write(data[full:])
    return [language(lib, model, codes, data[at:min(at + FULL, full)]) for at in range(0, full, FULL)]


if __name__ == "__main__":
    tiny = load()
    if len(sys.argv) > 1:
        print(json.dumps({folder: hear(*tiny, folder, sys.argv[1] == "last") for folder in sys.argv[2:]}))
    else:
        print(f"TinyASR works here, it knows {len(set(tiny[2]) - {'other'})} languages")
