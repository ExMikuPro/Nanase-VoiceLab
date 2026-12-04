"""Remotion audio variants must preserve the frame budget and exported script."""
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from app.journey import mp3_materials


class MaterialExportTest(unittest.TestCase):
    def test_mp3_preserves_clip_length_and_manifest(self):
        # This length exercises encoder delay/padding at a partial MP3 frame.
        frames = 67
        rate = 24000
        audio = 0.1 * np.sin(2 * np.pi * 220 * np.arange(frames * 800) / rate)
        wav = io.BytesIO()
        sf.write(wav, audio, rate, format="WAV")
        clip = {"id": "cue", "file": "audio/demo/cue.wav", "durationFrames": frames,
                "seed": 2801, "ttsText": "测试", "key": "original", "sha256": "original"}
        manifest_path = "src/video/episodes/demo/audio-manifest.json"
        script_path = "src/video/episodes/demo/script.json"
        with tempfile.TemporaryDirectory() as staging:
            folder = Path(staging)
            (folder / "plan.json").write_text('{"episode":"demo"}')
            with zipfile.ZipFile(folder / "materials.zip", "w") as package:
                package.writestr("public/" + clip["file"], wav.getvalue())
                package.writestr(manifest_path, json.dumps({"clips": [clip]}))
                package.writestr(script_path, '{"scenes":[]}')
            target = mp3_materials(folder)
            with zipfile.ZipFile(target) as package:
                result = json.loads(package.read(manifest_path))["clips"][0]
                self.assertEqual(result["file"], "audio/demo/cue.mp3")
                data = package.read("public/" + result["file"])
                digest = hashlib.sha256(data).hexdigest()
                self.assertEqual(result, {**clip, "file": "audio/demo/cue.mp3",
                                         "key": digest[:16], "sha256": digest})
                self.assertEqual(package.read(script_path), b'{"scenes":[]}')
                self.assertNotIn("public/" + clip["file"], package.namelist())
                decoded, sr = sf.read(io.BytesIO(data))
                self.assertEqual((len(decoded), sr), (frames * 800, rate))
