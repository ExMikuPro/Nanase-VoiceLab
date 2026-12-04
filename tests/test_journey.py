"""Timing contracts for mio-compiler-journey, independent of the MLX model."""

import io
import unittest
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf

from app.journey import (
    FPS,
    RATE,
    CueEdit,
    ImportRequest,
    build_plan,
    fit_audio,
    generate_clip,
    revise_cue,
)
from app.reference_models import BASE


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
    def test_project_offsets_and_original_text(self):
        data = inputs()
        data["script"]["scenes"][0]["cues"][1]["ttsText"] = "本集结束。"
        plan = build_plan(ImportRequest.model_validate(data))
        self.assertEqual(plan["language"], "Chinese")
        self.assertEqual(plan["cues"][0]["ttsText"], "IR 和 FIRST，")
        self.assertEqual(plan["cues"][1]["ttsText"], "本集结束。")
        # First lead, explicit 16.5-frame pause rounded like JS, scene transition.
        self.assertEqual([c["start"] for c in plan["cues"]], [36, 83, 173])
        self.assertEqual(plan["totalFrames"], 500)

    @patch("app.narrator.reference")
    def test_fixed_voice_ignores_prior_design_settings(self, _reference):
        data = inputs()
        design = build_plan(ImportRequest.model_validate(data))
        self.assertNotIn("voiceId", design)
        del data["instruct"]
        data["voiceId"] = "patient-teacher"
        reference = build_plan(ImportRequest.model_validate(data))
        data.update(instruct="another voice", voiceSeed=99, model="5bit")
        self.assertEqual(build_plan(ImportRequest.model_validate(data)), reference)
        self.assertEqual(reference["model"], BASE)
        self.assertEqual(reference["cues"], design["cues"])
        self.assertNotIn("instruct", reference)
        self.assertEqual(len(reference["referenceAudioSha256"]), 64)
        self.assertEqual(len(reference["referenceTextSha256"]), 64)

    def test_dialogue_edits_use_original_text_and_keep_timing(self):
        data = inputs()
        del data["script"]["scenes"][0]["cues"][0]["pauseAfter"]
        plan = build_plan(ImportRequest.model_validate(data))
        windows = [(c["start"], c["durationFrames"]) for c in plan["cues"]]
        edit = CueEdit(cueId="a", text="换成 IR。")
        self.assertTrue(revise_cue(plan, data["script"], edit, "first"))
        self.assertEqual(plan["cues"][0]["ttsText"], edit.text)
        self.assertFalse(revise_cue(plan, data["script"], edit, "second"))
        revise_cue(plan, data["script"], CueEdit(cueId="b", text="新的一句。"), "second")
        rebuilt = build_plan(ImportRequest.model_validate(data))
        self.assertEqual(rebuilt["cues"], plan["cues"])
        self.assertEqual(windows, [(c["start"], c["durationFrames"]) for c in rebuilt["cues"]])
        self.assertEqual(plan["edit"], {"parentJob": "second", "originalJob": "first", "cueId": "b"})

    def test_reading_and_caption_roundtrip_independently(self):
        data = inputs()
        script = data["script"]
        plan = build_plan(ImportRequest.model_validate(data))
        reading = CueEdit(cueId="a", mode="pronunciation", text="艾阿尔 和 FIRST，")
        revise_cue(plan, script, reading, "parent")
        self.assertEqual(plan["cues"][0]["text"], "IR 和 FIRST，")
        self.assertEqual(plan["cues"][0]["ttsText"], reading.text)
        subtitle = CueEdit(cueId="a", mode="subtitle", text="IR 与 FIRST。")
        revise_cue(plan, script, subtitle, "child")
        self.assertEqual(script["scenes"][0]["cues"][0]["ttsText"], reading.text)
        self.assertEqual(build_plan(ImportRequest.model_validate(data))["cues"], plan["cues"])
        self.assertFalse(revise_cue(plan, script, subtitle, "child"))

    def test_selected_retry_seed_is_locked_for_edits(self):
        plan = build_plan(ImportRequest.model_validate({**inputs(), "voiceSeed": 2**32 - 1}))
        cue = plan["cues"][0]
        synth = Mock(return_value=b"wav")
        wave = np.ones(24000, dtype="float32")
        with patch("app.journey.fit_audio", side_effect=[(wave, 1.6, 2), (wave, 1.1, 1)]):
            *_, winner = generate_clip(synth, plan, cue)
        self.assertEqual([call.kwargs["seed"] for call in synth.call_args_list], [2**32 - 1, 0])
        self.assertEqual(winner, 0)
        plan["edit"] = {"seed": winner}
        synth.reset_mock()
        with patch("app.journey.fit_audio", return_value=(wave, 1.5, 2)):
            *_, seed = generate_clip(synth, plan, cue)
        self.assertEqual(seed, winner)
        self.assertEqual([call.kwargs["seed"] for call in synth.call_args_list], [winner])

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
