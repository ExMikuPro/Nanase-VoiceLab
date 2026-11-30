"""Timing contracts for mio-compiler-journey, independent of the MLX model."""

import io
import unittest

import numpy as np
import soundfile as sf

from app.journey import FPS, RATE, ImportRequest, build_plan, fit_audio


def inputs():
    return {
        "instruct": "Narrate clearly.",
        "script": {
            "episode": "episode-01",
            "language": "zh-CN",
            "pronunciations": {"IR": "艾尔"},
            "scenes": [
                {
                    "id": "scene01",
                    "cues": [
                        {"id": "a", "text": "IR 和 FIRST，", "pauseAfter": 0.55},
                        {"id": "b", "text": "结束。"},
                    ],
                },
                {"id": "scene13", "cues": [{"id": "c", "text": "片尾"}]},
            ],
        },
        "manifest": {
            "fps": 30,
            "clips": [{"id": i, "durationFrames": 30} for i in "abc"],
        },
    }


class JourneyTest(unittest.TestCase):
    def test_project_offsets_and_pronunciation(self):
        plan = build_plan(ImportRequest.model_validate(inputs()))
        self.assertEqual(plan["language"], "Chinese")
        self.assertEqual(plan["cues"][0]["ttsText"], "艾尔 和 FIRST，")
        # First lead, explicit 16.5-frame pause rounded like JS, scene transition.
        self.assertEqual([c["start"] for c in plan["cues"]], [36, 83, 173])
        self.assertEqual(plan["totalFrames"], 500)

    def test_bad_manifests(self):
        for invalid in ("missing", "duplicate", "fps"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                data = inputs()
                if invalid == "missing":
                    data["manifest"]["clips"].pop()
                if invalid == "duplicate":
                    data["script"]["scenes"][1]["cues"][0]["id"] = "a"
                if invalid == "fps":
                    data["manifest"]["fps"] = 24
                build_plan(ImportRequest.model_validate(data))

    def test_long_and_short_windows(self):
        t = np.arange(RATE) / RATE
        raw = io.BytesIO()
        sf.write(raw, 0.2 * np.sin(2 * np.pi * 220 * t), RATE, format="WAV")
        for budget in (15, 45):
            fitted, tempo, _ = fit_audio(raw.getvalue(), budget)
            self.assertEqual(len(fitted), budget * RATE // FPS)
            self.assertGreater(np.max(np.abs(fitted)), 0.01)
            if budget == 45:
                self.assertEqual(tempo, 1)
                self.assertTrue(np.all(fitted[RATE:] == 0))
            else:
                self.assertGreater(tempo, 1)
                spectrum = np.abs(np.fft.rfft(fitted))
                self.assertAlmostEqual(
                    np.argmax(spectrum) * RATE / len(fitted), 220, delta=5
                )
