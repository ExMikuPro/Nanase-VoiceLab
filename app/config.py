import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
from huggingface_hub import constants, snapshot_download

MODELS = json.loads((ROOT / "models.json").read_text())
DEFAULT = os.getenv("VOICELAB_MODEL", "8bit")
OUTPUTS = ROOT / "outputs"
LOGS = ROOT / "logs"
CACHE = Path(constants.HF_HUB_CACHE).expanduser().resolve()
LANGUAGES = ("Japanese", "Chinese", "English")
API_PORT = int(os.getenv("VOICELAB_API_PORT", "8000"))


def snapshot(key):
    spec = MODELS[key]
    folder = "models--" + spec["repo"].replace("/", "--")
    return CACHE / folder / "snapshots" / spec["revision"]


@lru_cache(maxsize=2)
def prepare(key):
    """Verify the pinned Git blobs and LFS objects once per process."""
    spec = MODELS[key]
    path = snapshot(key)
    if CACHE.is_relative_to(ROOT):
        raise ValueError("HF_HUB_CACHE must be outside the project")
    if not all((path / name).is_file() for name in spec["files"]):
        snapshot_download(spec["repo"], revision=spec["revision"], cache_dir=CACHE, token=False)
    for name, entry in spec["files"].items():
        file = path / name
        size = file.stat().st_size
        digest = entry["digest"]
        with file.open("rb") as reader:
            if len(digest) == 64:
                check = hashlib.file_digest(reader, "sha256")
            else:
                check = hashlib.sha1(f"blob {size}\0".encode())
                for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                    check.update(chunk)
        if size != entry["bytes"] or check.hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {file}")
    return path


def profiles():
    return {p.parent.name: json.loads(p.read_text()) for p in
            sorted((ROOT / "characters").glob("*/voice_profile.json"))}
