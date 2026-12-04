const $ = id => document.getElementById(id);
const svgNamespace = "http://www.w3.org/2000/svg";

function fluentIcon(name) {
  const svg = document.createElementNS(svgNamespace, "svg");
  svg.setAttribute("class", "ui-icon");
  svg.setAttribute("fill", "currentColor");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const use = document.createElementNS(svgNamespace, "use");
  use.setAttribute("href", "#icon-" + name);
  svg.append(use);
  return svg;
}

function setIconLabel(element, icon, text) {
  element.classList.add("icon-label");
  element.replaceChildren(fluentIcon(icon), text);
}

let config;
let projectMode = false;
let activeProfileId;
const directionFields = ["description", "emotion", "pitch", "pace", "pronunciation"];
const textureButtons = [...$("voice-textures").querySelectorAll("button")];
function message(text, error=false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", error);
}
async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.text();
    let detail;
    try { detail = JSON.parse(body).detail; } catch { detail = body; }
    if (Array.isArray(detail)) {
      detail = detail.map(error => `${error.loc.slice(1).join(".")} · ${error.msg}`).join("；");
    }
    throw new Error(String(detail ?? body).slice(0, 500));
  }
  return response.json();
}
function options(id, values) {
  $(id).replaceChildren(...values.map(value => new Option(value, value)));
}
function profileDirection(profile) {
  return {
    description: [profile.description, profile.timbre].map(value => value?.trim()).filter(Boolean).join(" "),
    emotion: profile.emotions?.[0]?.trim() ?? "",
    pitch: profile.pitch?.trim() ?? "",
    pace: profile.pace?.trim() ?? "",
    pronunciation: profile.pronunciation?.trim() ?? "",
    textures: textureButtons.map(button => button.dataset.value).filter(value => profile.textures?.includes(value)),
  };
}

function readDirection() {
  const fields = Object.fromEntries(directionFields.map(id => [id, $(id).value.trim()]));
  const textures = textureButtons.filter(button => button.getAttribute("aria-pressed") === "true")
    .map(button => button.dataset.value);
  return {...fields, textures};
}

function composeInstruct(direction) {
  return [...directionFields.map(id => direction[id]), ...direction.textures].filter(Boolean).join(" ");
}

function syncDirection() {
  const direction = readDirection();
  $("instruct-preview").textContent = composeInstruct(direction);
  for (const [id, value] of [["emotion-options", direction.emotion], ["pace-options", direction.pace]]) {
    for (const button of $(id).querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button.dataset.value === value));
    }
  }
  $("profile-actions").hidden = projectMode || $("use-json").checked || !activeProfileId ||
    JSON.stringify(direction) === JSON.stringify(profileDirection(config.profiles[activeProfileId]));
}

function resetDirection() {
  const direction = profileDirection(config.profiles[activeProfileId]);
  for (const id of directionFields) $(id).value = direction[id];
  for (const button of textureButtons) {
    button.setAttribute("aria-pressed", String(direction.textures.includes(button.dataset.value)));
  }
  syncDirection();
}

function selectProfile() {
  const previous = config.profiles[activeProfileId];
  activeProfileId = $("character").value;
  const profile = config.profiles[activeProfileId];
  const line = $("line");
  if (!line.value.trim() || line.value === previous?.test_line) line.value = profile.test_line ?? "";
  $("language").value = profile.language;
  const emotions = [...new Set([...(profile.emotions ?? []), "平静", "轻快", "温柔"].filter(Boolean))];
  options("emotions", emotions);
  $("emotion-options").replaceChildren(...emotions.map(emotion => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.value = emotion;
    button.textContent = emotion;
    return button;
  }));
  resetDirection();
}

function updateProfiles(selected) {
  const character = $("character");
  character.replaceChildren(...Object.entries(config.profiles).map(([key, profile]) => new Option(profile.name, key)));
  if (selected) character.value = selected;
  selectProfile();
}
async function historyList() {
  const rows = await api("/lab/history");
  if (projectMode) return;
  $("empty").hidden = rows.length > 0;
  syncHistory(rows);
  if (typeof refreshOpenLibrary === "function") refreshOpenLibrary("takes");
}
function syncList(container, items, keyOf, create, update = () => {}) {
  const keys = new Set(items.map(keyOf));
  const existing = new Map();
  for (const child of [...container.children]) {
    const key = child.dataset.itemKey;
    if (keys.has(key)) existing.set(key, child);
    else child.remove();
  }
  let cursor = container.firstElementChild;
  for (const item of items) {
    const key = keyOf(item);
    const node = existing.get(key) ?? create(item);
    node.dataset.itemKey = key;
    if (node !== cursor) {
      if (node.parentElement === container && container.moveBefore) container.moveBefore(node, cursor);
      else container.insertBefore(node, cursor);
    }
    update(node, item);
    cursor = node.nextElementSibling;
  }
}
function syncTakes(container, rows) {
  syncList(container, rows, row => row.url, renderTake, updateTakeLabel);
}
function syncHistory(rows) {
  const entries = new Map();
  for (const row of rows) {
    const key = row.candidate_group_id ?? row.url;
    if (!entries.has(key)) entries.set(key, {key, candidateGroup: Boolean(row.candidate_group_id), takes: []});
    entries.get(key).takes.push(row);
  }
  syncList($("history"), [...entries.values()], entry => entry.key, entry => {
    if (!entry.candidateGroup) return renderTake(entry.takes[0]);
    return $("candidate-group").content.firstElementChild.cloneNode(true);
  }, (node, entry) => {
    const [take] = entry.takes;
    if (!entry.candidateGroup) {
      updateTakeLabel(node, take);
      return;
    }
    const title = node.querySelector("summary strong");
    if (title.textContent !== take.text) title.textContent = take.text;
    const count = node.querySelector("summary span");
    const label = "×" + entry.takes.length;
    if (count.textContent !== label) count.textContent = label;
    syncTakes(node.querySelector(".candidate-takes"), entry.takes);
  });
}
function updateTakeLabel(node, row) {
  const name = row.display_name ?? row.text;
  const title = node.querySelector("strong");
  if (title.textContent !== name) title.textContent = name;
  title.title = row.display_name ? row.text : "";
  const folder = node.querySelector(".take-folder");
  folder.hidden = !row.folder;
  if (folder.textContent !== (row.folder ?? "")) folder.textContent = row.folder ?? "";
  node.querySelector("a").download = row.display_name ?? "";
}
function renderTake(row) {
    const node = $("card").content.cloneNode(true);
    node.querySelector("strong").textContent = row.text;
    node.querySelector("small").textContent = [row.name ?? row.character,
      ...(row.kind === "audition" ? ["角色试音"] : []),
      ...(row.seed == null ? [] : [`种子 ${row.seed}`]), row.model.split("/").pop(), row.language,
      new Date(row.created).toLocaleTimeString(), row.rate / 1000 + " kHz", row.duration.toFixed(2) + " s",
      "请求 " + row.elapsed.toFixed(2) + " s", "RTF " + row.rtf.toFixed(2)].join(" · ");
    node.querySelector("details p").textContent = row.instruct;
    const folder = document.createElement("small");
    folder.className = "take-folder";
    folder.hidden = true;
    node.querySelector(".takeinfo").append(folder);
    node.querySelector("audio").src = row.url;
    node.querySelector("a").href = row.url;
    return node.firstElementChild;
}
function busy(value) {
  for (const field of document.querySelectorAll("#studio select, #studio input, #studio textarea, #studio button, #project-help button, #unload")) field.disabled=value;
}
let cloneMode = false;
let cloneFile;
let clonePreviewUrl;

function setCloneAudio(file) {
  if (!file) return;
  const isAudio = file.type.startsWith("audio/") || /\.(wav|mp3|m4a|ogg|flac|aac|webm)$/i.test(file.name);
  if (!isAudio) {
    message("请拖入音频文件（WAV / MP3 / M4A / OGG / FLAC）。", true);
    return;
  }
  cloneFile = file;
  $("clone-file-name").textContent = file.name;
  if (clonePreviewUrl) URL.revokeObjectURL(clonePreviewUrl);
  clonePreviewUrl = URL.createObjectURL(file);
  const preview = $("clone-preview");
  preview.src = clonePreviewUrl;
  preview.hidden = false;
  message("");
}

function wireDropZone(element, onDrop) {
  element.addEventListener("dragover", event => {
    event.preventDefault();
    element.classList.add("over");
  });
  element.addEventListener("dragleave", () => element.classList.remove("over"));
  element.addEventListener("drop", async event => {
    event.preventDefault();
    element.classList.remove("over");
    await onDrop(event.dataTransfer);
  });
}

wireDropZone($("clone-drop"), data => {
  const file = data?.files?.[0];
  if (file) setCloneAudio(file);
});
$("clone-file").addEventListener("change", event => {
  const file = event.target.files?.[0];
  if (file) setCloneAudio(file);
});
wireDropZone($("clone-ref-text"), async data => {
  const file = data?.files?.[0];
  if (file) {
    const looksText = !file.type || file.type.startsWith("text/") || /\.(txt|md|srt|vtt|csv|json|lrc)$/i.test(file.name);
    if (!looksText) {
      message("请拖入文本文件（如 .txt / .md / .srt），或直接输入文字。", true);
      return;
    }
    $("clone-ref-text").value = (await file.text()).trim();
    message("");
    return;
  }
  const droppedText = data?.getData("text/plain");
  if (droppedText) {
    $("clone-ref-text").value = droppedText.trim();
    message("");
  }
});

function updateInputMode() {
  const useJson = $("use-json").checked;
  const useClone = cloneMode && !projectMode;
  $("input-mode").hidden = projectMode || useClone;
  $("form-input").hidden = useJson && !useClone;
  $("form-direction").hidden = useJson || useClone;
  $("candidate-count").hidden = useJson && !useClone;
  $("json-input").hidden = $("json-help").hidden = !useJson || useClone;
  $("clone-input").hidden = !useClone;
  $("character").closest("label").hidden = projectMode || useClone || useJson;
  $("model").closest("label").hidden = useClone;
  $("line").required = !useJson || useClone;
  $("description").required = !useJson && !useClone;
  $("clone-ref-text").required = useClone;
  syncDirection();
  message("");
}
function isJsonObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function readVoiceLines() {
  let value;
  try {
    value = JSON.parse($("voice-json").value);
  } catch {
    throw new Error("请输入有效的 JSON，可参考页面上的示例。");
  }
  if (!isJsonObject(value) || !Array.isArray(value.lines) || !value.lines.length) {
    throw new Error("请输入包含非空 lines 数组的 JSON 对象。");
  }
  if (Object.keys(value).length !== 1) throw new Error("JSON 顶层只支持 lines 字段。");
  return value.lines.map((line, index) => {
    const label = `第 ${index + 1} 条台词`;
    if (!isJsonObject(line)) throw new Error(`${label}必须是 JSON 对象。`);
    const fields = ["name", "text", "instruct"];
    for (const field of fields) {
      if (typeof line[field] !== "string" || !line[field].trim()) {
        throw new Error(`${label}的 ${field} 必须是非空字符串。`);
      }
    }
    const extra = Object.keys(line).find(field => !fields.includes(field) && field !== "duration_seconds");
    if (extra !== undefined) throw new Error(`${label}包含不支持的字段「${extra}」。`);
    const take = {name: line.name.trim(), text: line.text.trim(), instruct: line.instruct.trim()};
    if ("duration_seconds" in line) {
      const duration = line.duration_seconds;
      if (!Number.isFinite(duration) || duration < 0.1 || duration > 300) {
        throw new Error(`${label}的 duration_seconds 必须是 0.1 到 300 之间的数字（秒）。`);
      }
      take.duration_seconds = duration;
    }
    return take;
  });
}
$("character").addEventListener("change", selectProfile);
$("input-mode").addEventListener("change", updateInputMode);
$("form-direction").addEventListener("input", syncDirection);
for (const [id, field] of [["emotion-options", "emotion"], ["pace-options", "pace"]]) {
  $(id).addEventListener("click", event => {
    const button = event.target.closest("button[data-value]");
    if (!button) return;
    $(field).value = button.dataset.value;
    syncDirection();
  });
}
for (const button of textureButtons) {
  button.addEventListener("click", () => {
    button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true"));
    syncDirection();
  });
}
$("profile-reset").addEventListener("click", () => {
  resetDirection();
  $("character").focus();
});
$("description").addEventListener("invalid", () => {
  if ($("line").validity.valid) {
    $("form-direction").open = $("voice-base").open = true;
  }
});
$("studio").addEventListener("submit", async event => {
  event.preventDefault();
  if (projectMode) return;
  const useJson = $("use-json").checked;
  if (cloneMode) {
    if (!cloneFile) {
      message("请先拖入或选择参考音频。", true);
      $("clone-drop").focus();
      return;
    }
    const refText = $("clone-ref-text").value.trim();
    if (!refText) {
      message("请填写或拖入参考音频读出的台词。", true);
      $("clone-ref-text").focus();
      return;
    }
    const count = Number($("count").value);
    const groupId = count > 1 ? crypto.randomUUID() : undefined;
    busy(true);
    let timer;
    let saved = 0;
    try {
      for (let index = 0; index < count; index++) {
        const start = performance.now();
        const update = () => message(`正在克隆生成 ${index + 1} / ${count} · ${Math.floor((performance.now()-start)/1000)} 秒`);
        update();
        timer = setInterval(update, 1000);
        const form = new FormData();
        form.append("audio", cloneFile);
        form.append("ref_text", refText);
        form.append("text", $("line").value.trim());
        form.append("language", $("language").value);
        if (groupId) form.append("candidate_group_id", groupId);
        await api("/lab/clone", {method: "POST", body: form});
        saved++;
        clearInterval(timer);
        await historyList();
      }
      message(`已保存 ${saved} 份克隆试音`);
    } catch (error) {
      message(error.message, true);
    } finally {
      clearInterval(timer);
      busy(false);
    }
    return;
  }
  let takes;
  try {
    takes = useJson ? readVoiceLines() : Array.from({length: Number($("count").value)}, () => ({
      text: $("line").value,
      instruct: composeInstruct(readDirection()),
    }));
  } catch (error) {
    message(error.message, true);
    $("voice-json").focus();
    return;
  }
  const settings = {character: $("character").value, model: $("model").value,
    language: $("language").value};
  if (!useJson && takes.length > 1) settings.candidate_group_id = crypto.randomUUID();
  const kind = useJson ? "台词" : "候选";
  busy(true);
  let timer;
  let saved = 0;
  try {
    for (const [index, take] of takes.entries()) {
      const start = performance.now();
      const update = () => message(`正在生成${kind} ${index + 1} / ${takes.length} · ${Math.floor((performance.now()-start)/1000)} 秒`);
      update();
      timer = setInterval(update, 1000);
      await api("/lab/takes", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({...settings, ...take})});
      saved++;
      clearInterval(timer);
      await historyList();
    }
    message(`已保存 ${saved} 份试音`);
  } catch (error) {
    message(useJson ? `已保存 ${saved} / ${takes.length} 份试音。${error.message}` : error.message, true);
  }
  finally {clearInterval(timer); busy(false);}
});
$("unload").onclick = async () => {
  busy(true);
  try {await api("/lab/unload",{method:"POST"});message("模型已卸载");}
  catch(error){message(error.message,true);}
  finally{busy(false);}
};
async function init(){
  busy(true);
  config=await api("/lab/config");
  options("language",config.languages);
  options("model",config.models);
  $("model").value=config.default;
  updateProfiles(config.profiles.shione ? "shione" : undefined);
  updateInputMode();
  await historyList();
  busy(false);
}
const studioReady = init().catch(error=>message(error.message,true));
