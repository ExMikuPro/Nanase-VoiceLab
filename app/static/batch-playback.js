let activeBatchPlayback;

function createBatchPlayback() {
  const audio = document.createElement("audio");
  audio.className = "batch-playback-audio";
  audio.preload = "none";

  const button = document.createElement("button");
  button.type = "button";
  button.className = "batch-playback-button secondary";

  const status = document.createElement("span");
  status.className = "batch-playback-status";
  status.setAttribute("role", "status");

  let batch;
  let rows = [];
  let index = 0;
  let attempt = 0;
  let phase = "idle";

  function plannedLines() {
    return batch?.script_line_count ?? batch?.request.script.lines.length ?? 0;
  }

  function render(detail = "") {
    const playing = activeBatchPlayback === controller;
    const text = phase === "blocked" ? "继续连播" : playing ? "停止连播" : "连播";
    if (button.textContent !== text) setIconLabel(button, playing && phase !== "blocked" ? "pause" : "play", text);
    button.setAttribute("aria-label", batch ? batch.title + " · " + text : text);
    button.setAttribute("aria-pressed", String(playing));
    const hasUpcomingLines = plannedLines() &&
      !["done", "error", "cancelled"].includes(batch.status);
    button.hidden = !plannedLines();
    button.disabled = !playing && !rows.length && !hasUpcomingLines;
    if (status.textContent !== detail) status.textContent = detail;
  }

  function stop(detail = "") {
    if (activeBatchPlayback !== controller) return;
    activeBatchPlayback = undefined;
    attempt++;
    phase = "idle";
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    render(detail);
  }

  function advance() {
    if (activeBatchPlayback !== controller || phase === "playing" || phase === "blocked") return;
    const row = rows[index];
    if (!row) {
      if (["done", "error", "cancelled"].includes(batch.status)) {
        stop(batch.status === "done" ? "连播完成" : "已播完可用台词");
      } else {
        phase = "waiting";
        if (batch.status === "review") render("等待确认声线");
        else if (batch.status === "stopping") render("正在终止生成");
        else if (index < plannedLines()) render(`等待第 ${index + 1} 条台词生成`);
        else render("等待本组生成结束");
      }
      return;
    }

    const token = ++attempt;
    phase = "playing";
    audio.src = row.url;
    render(`正在连播 ${index + 1} / ${plannedLines()}`);
    audio.play().catch(error => {
      if (activeBatchPlayback !== controller || token !== attempt) return;
      if (error.name === "NotAllowedError") {
        phase = "blocked";
        render("点击继续连播");
      } else {
        stop(`第 ${index + 1} 条台词播放失败`);
      }
    });
  }

  audio.addEventListener("ended", () => {
    if (activeBatchPlayback !== controller || phase !== "playing" || !audio.ended) return;
    index++;
    phase = "waiting";
    advance();
  });

  button.addEventListener("click", () => {
    if (activeBatchPlayback === controller) {
      if (phase === "blocked") {
        phase = "waiting";
        advance();
      } else {
        stop();
      }
      return;
    }

    activeBatchPlayback?.stop();
    activeBatchPlayback = controller;
    index = 0;
    phase = "waiting";
    advance();
  });

  const controller = {
    audio, button, status, stop,
    update(updated, lines) {
      batch = updated;
      rows = lines;
      if (activeBatchPlayback !== controller) {
        render(status.textContent);
      } else if (phase === "waiting") {
        advance();
      }
    },
  };
  render();
  return controller;
}
