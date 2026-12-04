"""Pinned model snapshots used by the reference CLI and video narration."""

from huggingface_hub import snapshot_download

from .config import CACHE, USE_CUDA

ASR = "mlx-community/Qwen3-ASR-0.6B-8bit"
MLX_BASE = "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit"
BASE = "Qwen/Qwen3-TTS-12Hz-1.7B-Base" if USE_CUDA else MLX_BASE
SMALL_BASE = "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit"
MLX_DIALOGUE = "mlx-community/Breeze-TTS-2-mlx-4bit"
DIALOGUE = "BreezeBlue/Breeze-TTS-2" if USE_CUDA else MLX_DIALOGUE
REVISIONS = {
    ASR: "89e96d92ba34aca20b3e29fb10cc284097d1219f",
    MLX_BASE: "e7dd0585652209fa0d7783659aad4e8a324de11c",
    SMALL_BASE: "50f45ef0047cde7e84c2ef04326acb8ada2436a7",
    MLX_DIALOGUE: "3a06d26b172ea4ae1da2f42d708383e9c79d5526",
    "Qwen/Qwen3-TTS-12Hz-1.7B-Base": "fd4b254389122332181a7c3db7f27e918eec64e3",
    "BreezeBlue/Breeze-TTS-2": "3e28c5151381a722f1d8661b4118c298caa77aa4",
}


def model_path(repo):
    revision = REVISIONS[repo]
    path = CACHE / ("models--" + repo.replace("/", "--")) / "snapshots" / revision
    if repo == MLX_DIALOGUE:
        files = ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json",
                 "audio_tokenizer/config.json", "audio_tokenizer/model.safetensors")
        if not all((path / name).is_file() for name in files):
            snapshot_download(repo, revision=revision, cache_dir=CACHE, token=False,
                              allow_patterns=["*.json", "*.safetensors", "LICENSE", "NOTICE"])
        return path
    files = [
        "config.json",
        "model.safetensors",
        "vocab.json",
        "merges.txt",
        "tokenizer_config.json",
        "preprocessor_config.json",
        "generation_config.json",
    ]
    if repo != ASR:
        files += ["speech_tokenizer/config.json", "speech_tokenizer/model.safetensors"]
    if not all((path / name).is_file() for name in files):
        snapshot_download(repo, revision=revision, cache_dir=CACHE, token=False)
    return path
