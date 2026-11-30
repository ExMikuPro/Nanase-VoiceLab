"""Render the Mandarin audition shelf from the episode's original cues."""

import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import API_PORT, MODELS, OUTPUTS, ROOT
from app.journey import load_project_json


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, path)


def render_sample(session, output, model, text, style):
    payload = {
        "model": model["repo"],
        "lang_code": "Chinese",
        "input": text,
        "instruct": style["instruct"],
        "seed": style["seed"],
        "response_format": "wav",
    }
    digest = hashlib.sha256(
        (model["revision"] + json.dumps(payload, sort_keys=True)).encode()
    ).hexdigest()[:16]
    path = output / f"{style['id']}-{digest}.wav"
    if not path.exists():
        response = session.post(
            f"http://127.0.0.1:{API_PORT}/v1/audio/speech",
            json=payload,
            timeout=(5, 300),
        )
        response.raise_for_status()
        audio, rate = sf.read(io.BytesIO(response.content), dtype="float32")
        if (
            rate != 24000
            or audio.ndim != 1
            or not len(audio)
            or not np.isfinite(audio).all()
        ):
            raise ValueError(f"{style['id']}: invalid audio")
        rms = np.sqrt(np.mean(audio**2))
        if rms < 0.001:
            raise ValueError(f"{style['id']}: silent audio")
        # Match the episode's RMS target so playback level does not dominate the comparison.
        audio *= min(10 ** (-21 / 20) / rms, 0.89 / np.max(np.abs(audio)))
        buffer = io.BytesIO()
        sf.write(buffer, audio, rate, format="WAV", subtype="PCM_16")
        atomic_write(path, buffer.getvalue())
    duration = sf.info(path).duration
    return path, duration


def build_comparison():
    spec = json.loads((ROOT / "characters/natural-mandarin.json").read_text())
    model = MODELS[spec["model"]]
    output = OUTPUTS / "auditions"
    output.mkdir(exist_ok=True, parents=True)
    groups = []
    with requests.Session() as session:
        session.trust_env = False
        for group in spec["groups"]:
            instruct = "\n".join([*group["fields"].values(), spec["constraint"]])
            takes = []
            for number, seed in enumerate(spec["seeds"], 1):
                note = group.get("takeNotes", {}).get(str(number))
                take_prompt = (
                    "\n".join([*group["fields"].values(), note, spec["constraint"]])
                    if note
                    else instruct
                )
                style = {
                    "id": f"natural-{group['id']}-{number}",
                    "instruct": take_prompt,
                    "seed": seed,
                }
                path, duration = render_sample(
                    session, output, model, spec["text"], style
                )
                takes.append(
                    {
                        "id": style["id"],
                        "seed": seed,
                        "number": number,
                        **({"instruct": take_prompt, "note": note} if note else {}),
                        "url": "/audition-audio/" + path.name,
                        "duration": duration,
                    }
                )
                print(group["name"], number, f"{duration:.2f}s", flush=True)
            groups.append({**group, "instruct": instruct, "takes": takes})
    catalog = {**spec, "groups": groups, "revision": model["revision"]}
    atomic_write(
        output / "natural.json",
        json.dumps(catalog, ensure_ascii=False, indent=2).encode(),
    )


def main():
    spec = json.loads((ROOT / "characters/mandarin-auditions.json").read_text())
    script = load_project_json(spec["episode"], "script.json")
    lines = {c["id"]: c["text"] for scene in script["scenes"] for c in scene["cues"]}
    text = "".join(lines[key] for key in spec["cueIds"])
    model = MODELS[spec["model"]]
    output = OUTPUTS / "auditions"
    output.mkdir(exist_ok=True, parents=True)
    candidates = []
    with requests.Session() as session:
        session.trust_env = False
        for style in spec["styles"]:
            path, duration = render_sample(session, output, model, text, style)
            candidates.append(
                {**style, "url": "/audition-audio/" + path.name, "duration": duration}
            )
            print(style["name"], f"{duration:.2f}s", flush=True)
    catalog = {
        "episode": spec["episode"],
        "cueIds": spec["cueIds"],
        "text": text,
        "model": spec["model"],
        "revision": model["revision"],
        "styles": candidates,
    }
    atomic_write(
        output / "catalog.json",
        json.dumps(catalog, ensure_ascii=False, indent=2).encode(),
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--natural"]:
        build_comparison()
    elif not sys.argv[1:]:
        main()
    else:
        sys.exit("Usage: build_auditions.py [--natural]")
