"""Fetch the pinned Breeze inference code for the CUDA backend."""

import hashlib
import io
import os
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

REVISION = "a43d19e718b322e1cb3b2aa66f6d37d7945f4b21"
SHA256 = "7499519de8a5f563087032134958c5772ff7f58e9be7da7b9415f37200051c7b"
ARCHIVE = f"https://codeload.github.com/breezeblue-ai/breeze-tts/zip/{REVISION}"


def source_path():
    if os.name == "nt":
        cache = Path(os.environ["LOCALAPPDATA"]) / "MioVoiceCuda"
    else:
        cache = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache") / "mio-voicelab"
    name = f"breeze-tts-{REVISION}"
    target = cache / name
    if target.is_dir():
        return target

    cache.mkdir(parents=True, exist_ok=True)
    with urlopen(ARCHIVE, timeout=60) as response:
        archive = response.read(2 * 1024 * 1024)
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise ValueError("Breeze inference source archive checksum mismatch")

    with tempfile.TemporaryDirectory(dir=cache) as folder:
        with ZipFile(io.BytesIO(archive)) as bundle:
            bundle.extractall(folder)
        try:
            (Path(folder) / name).rename(target)
        except FileExistsError:
            # A concurrent launcher completed the same verified download.
            if not target.is_dir():
                raise
    return target
