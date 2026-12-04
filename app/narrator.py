"""Fixed reference voices for video narration."""

from dataclasses import dataclass
from hashlib import sha256

from .config import ROOT
from .reference_models import BASE, REVISIONS

DEFAULT_VOICE = "patient-teacher"


@dataclass(frozen=True)
class ReferenceVoice:
    name: str
    audio_sha: str
    text_sha: str
    seed: int


VOICES = {
    DEFAULT_VOICE: ReferenceVoice(
        "耐心老师",
        "b7adc2734bb1855782f7e5305b61a278ce3a826e9693cca457a5565ea737f994",
        "06dc5b73a41b9a357eca0a1cd295878eaeaf1384adc8089eb1be425101b1a365",
        2801,
    ),
    "sweet-girl": ReferenceVoice(
        "Sweet Girl",
        "cd3748b508375f3ae40608097a218997cd1036bd61b75c554370c21d125c329d",
        "1d74c4eeaae604632d59ef8a7d3c3ae4c8983dee53730e7b392d2e47640b6b9d",
        2802,
    ),
}


def available_voices():
    for voice_id, voice in VOICES.items():
        assets = ROOT / "characters" / voice_id
        if (assets / "reference.wav").is_file() and (assets / "reference.txt").is_file():
            yield voice_id, voice


def reference(voice_id):
    voice = VOICES[voice_id]
    assets = ROOT / "characters" / voice_id
    wav = assets / "reference.wav"
    try:
        text = (assets / "reference.txt").read_bytes()
        audio_hash = sha256(wav.read_bytes()).hexdigest()
    except OSError as exc:
        raise ValueError(f"无法读取{voice.name}参考素材：{exc.filename}") from exc
    if audio_hash != voice.audio_sha or sha256(text).hexdigest() != voice.text_sha:
        raise ValueError(
            f"{voice.name}的原声或逐字稿与已确认版本不一致，请恢复该角色的参考素材"
        )
    return wav, text.decode("utf-8").strip()


def settings(voice_id):
    if voice_id not in VOICES:
        raise ValueError("未知旁白声线")
    voice = VOICES[voice_id]
    reference(voice_id)
    return {
        "voiceId": voice_id,
        "voiceName": voice.name,
        "model": BASE,
        "revision": REVISIONS[BASE],
        "referenceAudioSha256": voice.audio_sha,
        "referenceTextSha256": voice.text_sha,
        "voiceSeed": voice.seed,
    }
