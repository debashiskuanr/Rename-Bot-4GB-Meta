# TinyASR (only its language detection)

Telegram's small speech model, from https://github.com/dkaraush/tinyasr, commit 82df8aaa266baacd80f54f80459028dd24e55b31.
Apache License 2.0 (`LICENSE`); `silero_vad.onnx` is from Silero VAD (MIT).

- `tinylid.bin` knows 78 languages, `silero_vad.onnx` finds the speech. Both are the unpacked files of its `models/`.
- `tinyasr-linux-x86_64.so` and `tinyasr-windows-amd64.dll` are its library, built without changes:
  `cargo rustc --release --features c-api --lib --crate-type cdylib`
- `hear.py` is ours. `python3 helper/tinyasr/hear.py` says whether it works on a machine.
