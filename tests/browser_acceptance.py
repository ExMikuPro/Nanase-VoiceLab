"""Run against a live workstation with Playwright and the Mac's installed Chrome."""

import hashlib
import json
import tempfile
import wave
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
url = json.loads((LOGS / "service.json").read_text())["ui"]
text = "おはよう！今日は何をしようか？"
description = (
    "A bright, friendly voice. Natural Tokyo Japanese. Keep the delivery relaxed."
)

with sync_playwright() as playwright, tempfile.TemporaryDirectory() as temp:
    browser = playwright.chromium.launch(channel="chrome", headless=False)
    page = browser.new_page(
        viewport={"width": 1320, "height": 960}, accept_downloads=True
    )
    page_errors = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.goto(url)
    expect(page.get_by_role("heading", name="角色试音室")).to_be_visible()
    expect(page.locator("#generate")).to_be_enabled()
    initial = page.locator("article").count()
    page.locator("#character").select_option("haruka")
    expect(page.locator("#line")).to_have_value("大丈夫。ゆっくり、一緒に考えよう。")
    page.locator("#character").select_option("shione")
    page.locator("#line").fill(text)
    page.locator("#form-direction > summary").click()
    page.locator("#voice-base > summary").click()
    page.locator("#description").fill(description)
    page.locator("#language").select_option("Japanese")
    page.locator("#model").select_option("8bit")
    page.locator("#count").select_option("2")
    page.get_by_role("button", name="生成语音").click()
    expect(page.locator("#status")).to_have_text("已保存 2 份试音", timeout=300000)
    expect(page.locator("article")).to_have_count(initial + 2)
    group = page.locator("#history > .candidate-group").first
    summary = group.locator(":scope > summary")
    expect(summary).to_have_text(f"{text} ×2")
    rows = group.locator("article")
    expect(rows).to_have_count(2)
    expect(rows.first).to_be_hidden()
    summary.click()
    row = rows.first
    expect(row).to_be_visible()
    expect(row.locator("strong")).to_have_text(text)
    audio = row.locator("audio")
    audio.scroll_into_view_if_needed()
    audio.click(position={"x": 20, "y": 19})
    page.wait_for_function("document.querySelector('audio').currentTime > 0.1")
    page.wait_for_function("document.querySelector('audio').ended", timeout=60000)
    with page.expect_download() as download:
        row.get_by_role("link", name="下载 WAV").click()
    saved = Path(temp) / download.value.suggested_filename
    download.value.save_as(saved)
    with wave.open(str(saved)) as wav:
        frames, rate = wav.getnframes(), wav.getframerate()
    history = page.request.get(url + "/lab/history").json()
    entry = history[0]
    assert rate == entry["rate"] and frames > 0 and description in entry["instruct"]
    original = ROOT / "outputs" / entry["character"] / Path(entry["url"]).name
    sha = hashlib.sha256(saved.read_bytes()).hexdigest()
    assert sha == hashlib.sha256(original.read_bytes()).hexdigest()
    page.reload()
    expect(page.locator("article")).to_have_count(initial + 2)
    expect(summary).to_have_text(f"{text} ×2")
    expect(rows.first).to_be_hidden()
    page.screenshot(path=str(LOGS / "browser.png"), full_page=True)
    assert not page_errors, page_errors
    report = {
        "browser": browser.version,
        "url": url,
        "generated": 2,
        "playback": "ended",
        "downloaded": download.value.suggested_filename,
        "sha256": sha,
        "rate": rate,
        "frames": frames,
        "history_survived_reload": True,
        "page_errors": page_errors,
    }
    (LOGS / "browser.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    browser.close()
