function writerPrompt(confirmedRoles) {
  return `请把剧本转换成可直接粘贴到配音工作台的 JSON。只输出一个合法的 JSON 对象，使用双引号，不加 Markdown 围栏、注释、尾随逗号或额外字段。

按下面的结构输出，用剧本内容替换示例。

{
  "title": "第一场 · 重逢",
  "auditions": [
    {
      "name": "小夏",
      "text": "你好，我是小夏。今天天气真好。",
      "instruct": "清亮柔和的年轻女声，普通话，音高适中，自然语速。"
    }
  ],
  "lines": [
    {
      "name": "小夏",
      "text": "原来你也在这里。",
      "instruct": "先短暂停顿，再带着一点惊喜轻声说出来。",
      "duration_seconds": 3.2
    }
  ]
}

生成规则
1. title 是本批配音组的标题。auditions 和 lines 都用数组，至少有一个数组里有内容。
2. auditions 用来定义角色的基础声线。每个新角色或明确要换声线的角色只出现一次。name 写角色名，text 写一到两句自然的试音词，instruct 描述音色、音高、发音和自然语速。只做试音时，将 lines 写为 []。
3. lines 按剧本顺序输出正式台词，一条台词一个对象。text 保留原台词和标点，把角色标签、舞台提示和情绪说明留在 text 之外。需要朗读的旁白也要给出固定的 name。
4. auditions 和 lines 的 name、text、instruct 都是必填的非空字符串。每条正式台词的 name 必须与一个新试音角色或项目里已确认的角色名完全一致。同一角色全程使用同一个名字。
5. lines 的 instruct 写这句怎么演，比如情绪、语速、停顿、重音和尾音。同一角色沿用同一声线，逐句调整表达。项目中已确认的声线会自动复用，除非我明确要求更换，否则不要给这些角色重复写 auditions。
6. duration_seconds 只用于 lines。剧本明确给出目标时长时，填写 0.1 到 300 之间的数字，单位是秒，可用小数。没有指定时长就省略该字段。所有角色都已有声线时，将 auditions 写为 []。

本项目已确认声线的角色名是 ${JSON.stringify(confirmedRoles)}。空数组表示当前没有已确认的角色。

剧本粘贴在下方。
`;
}

let projectId;
let projectList = [];
let projectView;
let pollTimer;
let refreshSequence = 0;
let freeInput;
let projectSubmitting = false;
let stoppingBatch;
const drafts = new Map();
let operation;
let menuTrigger;
let newestFirst = true;
let auditionSelection;
const narrowWorkspace = matchMedia("(max-width: 760px)");
const projectIcons = {
  folder: "文件夹", mic: "麦克风", chat: "对白", filmstrip: "影片",
  "book-open": "书本", headphones: "耳机", "music-note-2": "音符", sparkle: "灵感",
};
const projectColors = {
  "#275a4c": "深松绿", "#537360": "苔藓绿", "#3b5d70": "青灰蓝",
  "#8c5f45": "暖陶棕", "#a4433b": "砖红", "#6b5876": "暮紫",
};
const defaultProjectIcon = "folder";
const defaultProjectColor = "#275a4c";
const projectLanguages = ["Chinese", "English"];

function projectPath(id = projectId) {
  return "/lab/projects/" + encodeURIComponent(id);
}

function postJson(path, body) {
  return api(path, {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)});
}

let journeyMode = false;
let journeyObserver;

function syncJourneyFrameHeight() {
  const frame = $("journey-frame");
  const content = frame.contentDocument?.querySelector("main");
  if (!content) return;
  frame.style.height = Math.max(Math.ceil(content.getBoundingClientRect().height), 560) + "px";
}

$("journey-frame").addEventListener("load", () => {
  const frame = $("journey-frame");
  const content = frame.contentDocument?.querySelector("main");
  if (!content) return;
  journeyObserver?.disconnect();
  journeyObserver = new ResizeObserver(syncJourneyFrameHeight);
  journeyObserver.observe(content);
  syncJourneyFrameHeight();
});

function updateProjectsNav() {
  const inFree = !projectId && !cloneMode && !journeyMode;
  const inClone = !projectId && cloneMode && !journeyMode;
  const inJourney = !projectId && journeyMode;
  $("free-studio").toggleAttribute("aria-current", inFree);
  if (inFree) $("free-studio").setAttribute("aria-current", "page");
  $("voice-clone").toggleAttribute("aria-current", inClone);
  if (inClone) $("voice-clone").setAttribute("aria-current", "page");
  $("video-dubbing").toggleAttribute("aria-current", inJourney);
  if (inJourney) $("video-dubbing").setAttribute("aria-current", "page");
  $("project-list").replaceChildren(...projectList.map(project => {
    const row = document.createElement("div");
    row.className = "project-row";
    row.dataset.projectId = project.id;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "project-link";
    button.title = project.title;
    const icon = fluentIcon(project.icon ?? defaultProjectIcon);
    icon.style.color = project.color ?? defaultProjectColor;
    const name = document.createElement("span");
    name.className = "project-name";
    name.textContent = project.title;
    button.append(icon, name);
    if (project.id === projectId) button.setAttribute("aria-current", "page");
    button.addEventListener("click", () => selectWorkspace(project.id));
    row.append(button, actionTrigger(row, {...project, kind: "项目"}));
    return row;
  }));
}

function setProjectsSidebar(open) {
  const toggle = $("toggle-projects");
  const label = open ? "收起配音项目侧栏" : "展开配音项目侧栏";
  if (!open && $("projects-sidebar").contains(document.activeElement)) toggle.focus();
  $("projects-sidebar").hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
  toggle.setAttribute("aria-label", label);
  toggle.title = label;
}

function selectWorkspace(id, {clone = false, journey = false, hash = ""} = {}) {
  const nextClone = Boolean(clone && !id && !journey);
  const nextJourney = Boolean(journey && !id);
  const opened = (id !== projectId || nextClone !== cloneMode || nextJourney !== journeyMode || hash)
    ? openProject(id, {clone: nextClone, journey: nextJourney, hash}) : undefined;
  if (narrowWorkspace.matches) {
    setProjectsSidebar(false);
    $("workspace-title").focus({preventScroll: true});
  } else {
    $("projects-sidebar").querySelector('[aria-current="page"]').focus({preventScroll: true});
  }
  if (opened || narrowWorkspace.matches) window.scrollTo(0, 0);
  return opened;
}

function saveCurrentDraft() {
  const values = {text: $("voice-json").value, language: $("language").value, model: $("model").value};
  if (projectId) drafts.set(projectId, values);
  else if (!cloneMode && !journeyMode) freeInput = {...values, useJson: $("use-json").checked};
}

async function openProject(id, {clone = false, journey = false, hash = ""} = {}) {
  clearTimeout(pollTimer);
  activeBatchPlayback?.stop();
  saveCurrentDraft();
  projectId = id;
  setLibraryProject(id);
  projectMode = Boolean(id);
  journeyMode = Boolean(journey && !id);
  cloneMode = Boolean(clone && !id && !journeyMode);
  projectView = undefined;
  projectSubmitting = false;
  stoppingBatch = undefined;
  const url = new URL(location.href);
  if (id) {
    url.searchParams.set("project", id);
    url.searchParams.delete("mode");
  } else if (journeyMode) {
    url.searchParams.delete("project");
    url.searchParams.set("mode", "journey");
  } else if (cloneMode) {
    url.searchParams.delete("project");
    url.searchParams.set("mode", "clone");
  } else {
    url.searchParams.delete("project");
    url.searchParams.delete("mode");
  }
  history.replaceState(null, "", url);
  updateProjectsNav();
  $("workspace-title").textContent = projectList.find(project => project.id === id)?.title ??
    (journeyMode ? "视频台本配音" : cloneMode ? "声音克隆" : "角色试音室");
  $("workspace-engine").textContent = id ? "项目配音" :
    journeyMode ? "Mio Compiler Journey" : cloneMode ? "Qwen3-TTS / Base" : "Qwen3-TTS / VoiceDesign";
  $("studio-view").hidden = journeyMode;
  $("journey-view").hidden = !journeyMode;
  if (journeyMode) {
    $("project-views").hidden = true;
    $("project-file-slot").hidden = true;
    const frame = $("journey-frame");
    const target = "/journey?embed=1" + hash;
    if (frame.getAttribute("src") !== target) frame.src = target;
    else syncJourneyFrameHeight();
    return;
  }
  $("project-file-slot").hidden = false;
  $("library-title").textContent = id ? "配音组" : "试音记录";
  $("input-mode").hidden = Boolean(id || cloneMode);
  $("character").closest("label").hidden = Boolean(id || cloneMode);
  $("free-json-help").hidden = Boolean(id);
  $("project-help").hidden = !id;
  $("json-help").open = false;
  $("project-voices").hidden = true;
  $("project-voices").open = false;
  $("project-voice-list").replaceChildren();
  $("project-templates").hidden = true;
  $("project-templates").open = false;
  $("project-template-list").replaceChildren();
  $("pending-review").hidden = true;
  $("pending-review-list").replaceChildren();
  $("batch-sort").hidden = !id;
  $("history").replaceChildren();
  $("empty").hidden = true;
  const next = id ? drafts.get(id) : freeInput;
  options("language", id ? projectLanguages : config.languages);
  $("language").value = next?.language ?? (id ? "Chinese" : config.profiles[$("character").value].language);
  $("model").value = next?.model ?? config.default;
  $("voice-json").value = next?.text ?? "";
  $("use-json").checked = Boolean(id || (!cloneMode && next?.useJson));
  if (!$("use-json").checked) $("input-mode").querySelector('input[value="form"]').checked = true;
  $("generate").textContent = id ? "开始生成" : "生成语音";
  $("generate").classList.remove("stop-generation");
  updateInputMode();
  $("generate").disabled = Boolean(id);
  try {
    if (id) {
      await refreshProject(id);
      const latest = projectView?.batches.find(batch => !batch.request.reroll_audition && !batch.source_deleted)?.request;
      if (id === projectId && !next && latest) {
        $("voice-json").value = originalJson(latest);
        $("language").value = latest.language;
        $("model").value = latest.model;
      }
    } else {
      $("empty").textContent = "生成后可在这里试听、比较和下载 WAV。";
      await historyList();
    }
  } catch (error) {
    if (id === projectId) message(error.message, true);
  }
}

function batchStatus(batch) {
  switch (batch.status) {
    case "done": return "已完成";
    case "review": return "待试听确认";
    case "cancelled": return "已终止";
    case "error": return "生成中断";
    default: return batch.current;
  }
}

function originalJson(request) {
  return request.source_json ?? JSON.stringify(request.script, null, 2);
}

function renderReview(batch) {
  const section = document.createElement("section");
  section.className = "pending-voice-review";
  const title = document.createElement("h3");
  title.textContent = batch.title;
  const controls = document.createElement("div");
  controls.className = "project-actions batch-actions";
  const approve = document.createElement("button");
  approve.type = "button";
  approve.textContent = batch.request.script.lines.length ? "确认声线并生成台词" : "确认并保存声线";
  approve.className = "approve-voices";
  approve.addEventListener("click", async () => {
    const id = projectId;
    approve.disabled = true;
    try {
      await postJson(projectPath(id) + "/batches/" + batch.id + "/approve");
      await refreshProject(id);
    } catch (error) {
      if (projectId === id) message(error.message, true);
      approve.disabled = false;
    }
  });
  const revise = document.createElement("button");
  revise.type = "button";
  revise.className = "secondary revise-audition-json";
  revise.textContent = "载入 JSON 修改试音";
  revise.addEventListener("click", () => {
    $("voice-json").value = originalJson(batch.request);
    $("language").value = batch.request.language;
    $("model").value = batch.request.model;
    $("voice-json").focus();
  });
  controls.append(approve, revise);
  const takes = document.createElement("div");
  takes.className = "review-takes";
  syncTakes(takes, batch.takes.filter(row => row.kind === "audition"));
  section.append(title, takes, controls);
  return section;
}

function renderVoiceVersion(version, index) {
  const section = document.createElement("section");
  section.className = "voice-version";
  const heading = document.createElement("div");
  heading.className = "voice-version-heading";
  const label = document.createElement("strong");
  heading.append(label);
  const select = document.createElement("button");
  select.type = "button";
  select.className = "secondary select-voice-version";
  select.textContent = `使用 V${index + 1}`;
  select.addEventListener("click", async () => {
    const id = projectId;
    select.disabled = true;
    try {
      await api(projectPath(id) + "/voices", {method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({name: version.name, url: version.url})});
      await refreshProject(id);
      if (id === projectId) message(`${version.name} 的当前声线已切换到 V${index + 1}。`);
    } catch (error) {
      if (id === projectId) message(error.message, true);
      select.disabled = false;
    }
  });
  heading.append(select);
  section.append(heading, renderTake(version));
  return section;
}

function renderVoiceVersionGroup(name) {
  const group = document.createElement("details");
  group.className = "voice-group voice-version-group";
  const summary = document.createElement("summary");
  const title = document.createElement("strong");
  title.textContent = name;
  const status = document.createElement("span");
  summary.append(title, status);
  const controls = document.createElement("div");
  controls.className = "project-actions voice-version-actions";
  const regenerate = document.createElement("button");
  regenerate.type = "button";
  regenerate.className = "secondary reroll-voice";
  regenerate.textContent = "从当前 JSON 重新生成";
  regenerate.addEventListener("click", () => openVoiceRegeneration(name));
  controls.append(regenerate);
  const list = document.createElement("div");
  list.className = "voice-version-list";
  group.append(summary, controls, list);
  return group;
}

function renderVoiceVersions(project, running) {
  const voices = Object.entries(project.voice_versions).map(([name, versions]) => ({
    name, versions, current: versions.findIndex(version => version.url === project.voices[name]?.url),
  }));
  const confirmed = voices.filter(({current}) => current >= 0);
  $("project-voice-count").textContent = `${confirmed.length} 个角色`;
  const badges = confirmed.slice(0, 3).map(({name, current}) => {
    const badge = document.createElement("span");
    badge.className = "voice-badge";
    badge.title = `${name} V${current + 1}`;
    const role = document.createElement("span");
    role.className = "voice-badge-name";
    role.textContent = name;
    badge.append(role, ` V${current + 1}`);
    return badge;
  });
  if (confirmed.length > badges.length) {
    const more = document.createElement("span");
    more.className = "voice-badge";
    more.textContent = `+${confirmed.length - badges.length}`;
    badges.push(more);
  }
  $("project-voice-badges").replaceChildren(...badges);
  $("project-voices-empty").hidden = voices.length > 0;
  $("project-voices").hidden = false;
  syncList($("project-voice-list"), voices, ({name}) => name, ({name}) => renderVoiceVersionGroup(name),
    (group, {versions, current}) => {
      const selected = current >= 0 ? `当前 V${current + 1}` : "未设为当前声线";
      group.querySelector("summary span").textContent = `${versions.length} 个版本 · ${selected}`;
      group.querySelector(".reroll-voice").disabled = running;
      syncList(group.querySelector(".voice-version-list"), [...versions.entries()].reverse(),
        ([, version]) => version.url, ([index, version]) => renderVoiceVersion(version, index),
        (section, [index]) => {
          section.querySelector(".voice-version-heading strong").textContent =
            `V${index + 1}` + (index === current ? " · 当前声线" : "");
          const button = section.querySelector(".select-voice-version");
          button.hidden = index === current;
          button.disabled = running;
        });
    });
}

function openVoiceRegeneration(name) {
  let script;
  try {
    script = JSON.parse($("voice-json").value);
  } catch {
    message("请先在编辑器里输入有效的 JSON。", true);
    $("voice-json").focus();
    return;
  }
  const choices = [];
  for (const [field, label] of [["auditions", "试音词"], ["lines", "台词"]]) {
    if (!Array.isArray(script?.[field])) continue;
    script[field].forEach((line, index) => {
      if (typeof line?.name !== "string" || line.name.trim() !== name ||
          typeof line.text !== "string" || !line.text.trim() ||
          typeof line.instruct !== "string" || !line.instruct.trim()) return;
      choices.push({label: `${label} ${index + 1}`, sample: {
        name, text: line.text, instruct: line.instruct,
      }});
    });
  }
  if (!choices.length) {
    message(`当前 JSON 里没有「${name}」带声音指导的试音词或台词。`, true);
    $("voice-json").focus();
    return;
  }
  auditionSelection = {projectId, choices};
  $("voice-regenerate-title").textContent = `重新试音 · ${name}`;
  $("voice-regenerate-error").textContent = "";
  const fieldset = $("voice-regenerate-options");
  const legend = fieldset.querySelector("legend");
  fieldset.replaceChildren(legend, ...choices.map((choice, index) => {
    const label = document.createElement("label");
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "audition-source";
    radio.value = index;
    radio.checked = index === 0;
    const text = document.createElement("span");
    text.textContent = `${choice.label} · ${choice.sample.text}`;
    label.append(radio, text);
    return label;
  }));
  $("voice-regenerate").showModal();
}

function renderBatch(batch) {
  const group = document.createElement("details");
  group.className = "voice-group";
  group.dataset.batch = batch.id;
  group.open = batch.status === "running";
  const summary = document.createElement("summary");
  const heading = document.createElement("strong");
  const status = document.createElement("span");
  const playback = createBatchPlayback();
  summary.append(heading, status, playback.status);
  const source = document.createElement("details");
  source.className = "batch-source";
  const sourceSummary = document.createElement("summary");
  sourceSummary.textContent = "原始提示 JSON";
  const download = document.createElement("a");
  download.download = "";
  download.href = projectPath() + "/batches/" + batch.id + "/source";
  download.textContent = "下载 JSON";
  const pre = document.createElement("pre");
  pre.textContent = originalJson(batch.request);
  const lines = document.createElement("div");
  lines.className = "batch-lines";
  const error = document.createElement("p");
  error.className = "batch-error";
  source.append(sourceSummary, download, pre);
  group.append(summary, lines, source, error);
  const wrapper = document.createElement("div");
  wrapper.className = "voice-group-frame";
  wrapper.playback = playback;
  wrapper.fileActions = {
    kind: "配音组", id: projectId, batchId: batch.id,
    showSource() {
      group.open = source.open = true;
      sourceSummary.focus();
    },
  };
  const actions = document.createElement("div");
  actions.className = "voice-group-actions";
  actions.append(playback.button, actionTrigger(summary, wrapper.fileActions));
  wrapper.append(group, actions, playback.audio);
  return wrapper;
}

function renderProjectBatches(project, running) {
  const batches = newestFirst ? project.batches : [...project.batches].reverse();
  syncList($("history"), batches, batch => batch.id, renderBatch, (wrapper, batch) => {
    const lines = batch.takes.filter(row => row.kind === "line");
    wrapper.querySelector(".voice-group > summary strong").textContent = batch.title;
    wrapper.querySelector(".voice-group > summary span").textContent =
      batchStatus(batch) + " · " + lines.length + " 条台词";
    wrapper.querySelector(".file-actions").setAttribute("aria-label", batch.title + "的文件操作");
    Object.assign(wrapper.fileActions, {title: batch.title, hasAudio: lines.length > 0, busy: running});
    if (batch.source_deleted) {
      wrapper.querySelector(".batch-source")?.remove();
      wrapper.fileActions.showSource = undefined;
    }
    syncTakes(wrapper.querySelector(".batch-lines"), lines);
    wrapper.playback.update(batch, lines);
    const error = wrapper.querySelector(".batch-error");
    error.hidden = !batch.error;
    error.textContent = batch.error ?? "";
  });
  if (activeBatchPlayback && !activeBatchPlayback.audio.isConnected) activeBatchPlayback.stop();
}

function sortBatches(newest) {
  newestFirst = newest;
  $("sort-oldest").setAttribute("aria-pressed", String(!newest));
  $("sort-newest").setAttribute("aria-pressed", String(newest));
  if (projectView) {
    const running = Boolean(activeGeneration(projectView));
    renderProjectBatches(projectView, running);
  }
}

function activeGeneration(project = projectView) {
  return project?.batches.find(batch => ["queued", "running", "stopping"].includes(batch.status));
}

function updateGenerateButton(batch = activeGeneration()) {
  const button = $("generate");
  const active = Boolean(batch) || projectSubmitting;
  const stopping = batch && (batch.status === "stopping" || batch.id === stoppingBatch);
  button.textContent = stopping ? "正在终止…" : active ? "终止生成" : "开始生成";
  button.disabled = Boolean(stopping || projectSubmitting);
  button.classList.toggle("stop-generation", active);
}
$("sort-oldest").addEventListener("click", () => sortBatches(false));
$("sort-newest").addEventListener("click", () => sortBatches(true));

async function useProjectTemplate(template) {
  const audition = {
    name: template.name, text: template.test_line,
    instruct: composeInstruct(profileDirection(template)),
  };
  const editor = $("voice-json");
  try {
    if (!projectLanguages.includes(template.language)) {
      await navigator.clipboard.writeText(JSON.stringify({auditions: [audition]}, null, 2));
      message("已复制试音底稿。日语台词可在「自由试音」中生成。");
      return;
    }
    const source = editor.value.trim();
    const script = source ? JSON.parse(source) : {};
    if (!isJsonObject(script) || ("auditions" in script && !Array.isArray(script.auditions)) ||
        ("lines" in script && !Array.isArray(script.lines))) {
      throw new Error("请先修正当前 JSON 的 auditions 或 lines 数组。");
    }
    const auditions = script.auditions ?? [];
    if (auditions.some(row => typeof row?.name === "string" && row.name.trim() === template.name)) {
      throw new Error("当前 JSON 已有同名角色的试音，请先编辑或移除那条试音。");
    }
    if ((auditions.length || script.lines?.length) && $("language").value !== template.language) {
      throw new Error(`该模板的语言是 ${template.language}。请先确认并切换本批语言，或在空白台本里添加。`);
    }
    $("language").value = template.language;
    editor.value = JSON.stringify({...script, auditions: [...auditions, audition]}, null, 2);
    editor.focus();
    message(audition.text ? "已添加试音底稿，请确认试音词后生成。" : "已添加试音底稿，请填写试音词后生成。");
  } catch (error) {
    message(error instanceof SyntaxError ? "请先修正当前 JSON，再添加角色模板。" : error.message, true);
  }
}

function renderProjectTemplates(templates) {
  $("project-templates").hidden = templates.length === 0;
  $("project-template-count").textContent = `${templates.length} 个模板`;
  syncList($("project-template-list"), templates, template => template.id, template => {
    const row = document.createElement("div");
    row.className = "project-template-row";
    const label = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = template.name;
    const language = document.createElement("small");
    language.textContent = template.language;
    label.append(name, language);
    const action = document.createElement("button");
    action.type = "button";
    action.className = "secondary";
    action.textContent = projectLanguages.includes(template.language) ? "添加到试音" : "复制试音底稿";
    action.addEventListener("click", () => useProjectTemplate(template));
    row.append(label, action);
    return row;
  });
}

async function refreshProject(id) {
  if (id !== projectId) return;
  const sequence = ++refreshSequence;
  clearTimeout(pollTimer);
  const updated = await api(projectPath(id));
  if (id !== projectId || sequence !== refreshSequence) return;
  const job = activeGeneration(updated);
  const running = Boolean(job);
  updateGenerateButton(job ?? null);
  if (JSON.stringify(updated) !== JSON.stringify(projectView)) {
    renderVoiceVersions(updated, running);
    renderProjectTemplates(updated.templates ?? []);
    $("empty").textContent = "提交 JSON 后，可以在这里试听角色声线和下载每条台词。";
    $("empty").hidden = updated.batches.length > 0;
    const reviews = updated.batches.filter(batch => batch.status === "review");
    $("pending-review").hidden = reviews.length === 0;
    syncList($("pending-review-list"), reviews, batch => batch.id, renderReview, (section, batch) => {
      section.querySelector("h3").textContent = batch.title;
      section.querySelector(".approve-voices").disabled = running;
      section.querySelector(".revise-audition-json").hidden = Boolean(batch.source_deleted);
    });
    renderProjectBatches(updated, running);
    projectView = updated;
    refreshOpenLibrary(id);
  }
  if (running) pollProject(id);
}

function pollProject(id) {
  pollTimer = setTimeout(async () => {
    try {
      await refreshProject(id);
    } catch (error) {
      if (id !== projectId) return;
      message(error.message, true);
      pollProject(id);
    }
  }, 1500);
}

async function submitProjectScript(id, script, source, reroll = false) {
  projectSubmitting = true;
  updateGenerateButton();
  message("");
  try {
    return await postJson(projectPath(id) + "/batches", {
      character: $("character").value, model: $("model").value,
      language: $("language").value, script, source_json: source, reroll_audition: reroll,
    });
  } finally {
    if (id === projectId) {
      projectSubmitting = false;
      await refreshProject(id).catch(error => {
        updateGenerateButton();
        message(error.message, true);
      });
    }
  }
}

async function stopGeneration(id, batch) {
  stoppingBatch = batch.id;
  updateGenerateButton(batch);
  try {
    const result = await postJson(projectPath(id) + "/batches/" + batch.id + "/cancel");
    if (id === projectId && result.status === "stopping") message("已请求终止，已完成的音频会保留。");
    await refreshProject(id);
  } catch (error) {
    if (id === projectId) message(error.message, true);
  } finally {
    if (id === projectId) {
      stoppingBatch = undefined;
      updateGenerateButton();
    }
  }
}

$("studio").addEventListener("submit", async event => {
  if (!projectMode) return;
  event.preventDefault();
  const id = projectId;
  const batch = activeGeneration();
  if (batch) {
    if (batch.status !== "stopping" && !stoppingBatch) await stopGeneration(id, batch);
    return;
  }
  if (projectSubmitting) return;
  const source = $("voice-json").value;
  let script;
  try {
    script = JSON.parse(source);
  } catch {
    message("请输入有效的 JSON，可先载入示例。", true);
    $("voice-json").focus();
    return;
  }
  try {
    await submitProjectScript(id, script, source);
    if (id === projectId) message("已提交，进度显示在配音组中。");
  } catch (error) {
    if (id === projectId) message(error.message, true);
  }
});

$("voice-regenerate-cancel").addEventListener("click", () => $("voice-regenerate").close());
$("voice-regenerate").addEventListener("cancel", event => {
  if ($("voice-regenerate-submit").disabled) event.preventDefault();
});
$("voice-regenerate-form").addEventListener("submit", async event => {
  event.preventDefault();
  const {projectId: id, choices} = auditionSelection;
  const selected = new FormData(event.currentTarget).get("audition-source");
  const {sample} = choices[Number(selected)];
  const script = {title: `${sample.name} · 声线试音`, auditions: [sample], lines: []};
  const submit = $("voice-regenerate-submit");
  const cancel = $("voice-regenerate-cancel");
  submit.disabled = cancel.disabled = true;
  $("voice-regenerate-error").textContent = "";
  try {
    await submitProjectScript(id, script, JSON.stringify(script, null, 2), true);
    $("voice-regenerate").close();
    if (id === projectId) message(`正在生成「${sample.name}」的新试音，试听确认后保存为新版本。`);
  } catch (error) {
    $("voice-regenerate-error").textContent = error.message;
  } finally {
    submit.disabled = cancel.disabled = false;
  }
});

setProjectsSidebar(!narrowWorkspace.matches);
narrowWorkspace.addEventListener("change", event => setProjectsSidebar(!event.matches));
$("toggle-projects").addEventListener("click", () => setProjectsSidebar($("projects-sidebar").hidden));
$("project-list").addEventListener("scroll", () => closeFileMenu(), {passive: true});

function appearanceOption(name, value, title) {
  const label = document.createElement("label");
  label.className = "appearance-option";
  label.title = title;
  const input = document.createElement("input");
  input.type = "radio";
  input.name = name;
  input.value = value;
  input.setAttribute("aria-label", title);
  const face = document.createElement("span");
  face.className = "appearance-option-face";
  if (name === "icon") face.append(fluentIcon(value));
  else {
    face.classList.add("appearance-swatch");
    face.style.setProperty("--swatch-color", value);
  }
  label.append(input, face);
  return label;
}

for (const [name, options] of [["icon", projectIcons], ["color", projectColors]]) {
  $(`project-${name}-options`).append(...Object.entries(options).map(
    ([value, title]) => appearanceOption(name, value, title)));
}

function showProjectAppearance(before, {icon = defaultProjectIcon, color = defaultProjectColor} = {}) {
  const picker = $("project-appearance");
  before.before(picker);
  for (const input of picker.querySelectorAll("input")) {
    input.checked = input.value === (input.name === "icon" ? icon : color);
  }
  picker.style.setProperty("--appearance-color", color);
  picker.hidden = false;
}

$("project-appearance").addEventListener("change", event => {
  if (event.target.name === "color") {
    event.currentTarget.style.setProperty("--appearance-color", event.target.value);
  }
});

function projectAppearance(form) {
  const values = new FormData(form);
  return {icon: values.get("icon"), color: values.get("color")};
}

function showProjectDialog(creating) {
  const dialog = $("project-operation");
  $("project-create").hidden = !creating;
  $("operation-form").hidden = creating;
  dialog.setAttribute("aria-labelledby", creating ? "project-create-title" : "operation-title");
  dialog.showModal();
}

$("new-project").addEventListener("click", () => {
  $("project-create-error").textContent = "";
  showProjectAppearance($("project-title").closest("label"));
  showProjectDialog(true);
  $("project-title").focus();
});
$("project-create-cancel").addEventListener("click", () => $("project-operation").close());
$("project-create").addEventListener("submit", async event => {
  event.preventDefault();
  const submit = $("project-create-submit");
  const cancel = $("project-create-cancel");
  const errorOutput = $("project-create-error");
  const title = $("project-title").value.trim();
  if (!title) {
    errorOutput.textContent = "请输入项目名称。";
    $("project-title").focus();
    return;
  }
  const appearance = projectAppearance(event.currentTarget);
  const picker = $("project-appearance");
  submit.disabled = cancel.disabled = picker.disabled = true;
  errorOutput.textContent = "";
  try {
    const created = await postJson("/lab/projects", {title, ...appearance});
    projectList.unshift(created);
    $("project-title").value = "";
    $("project-operation").close();
    await selectWorkspace(created.id);
  } catch (error) {
    errorOutput.textContent = error.message;
  } finally {
    submit.disabled = cancel.disabled = picker.disabled = false;
  }
});
$("free-studio").addEventListener("click", () => selectWorkspace(undefined));
$("voice-clone").addEventListener("click", () => selectWorkspace(undefined, {clone: true}));
$("video-dubbing").addEventListener("click", () => selectWorkspace(undefined, {journey: true}));

function updateTemplateDestination() {
  const toProject = $("role-template-scope").value === "project";
  $("role-template-project-label").hidden = !toProject;
  $("role-template-project").required = toProject;
}

$("profile-save").addEventListener("click", () => {
  if (!readDirection().description) {
    $("form-direction").open = $("voice-base").open = true;
    $("description").focus();
    message("请输入音色描述后再保存模板。", true);
    return;
  }
  $("role-template-name").value = "";
  $("role-template-scope").value = "global";
  $("role-template-scope").querySelector('[value="project"]').disabled = !projectList.length;
  $("role-template-project").replaceChildren(...projectList.map(project => new Option(project.title, project.id)));
  updateTemplateDestination();
  $("role-template-error").textContent = "";
  $("role-template-dialog").showModal();
});
$("role-template-scope").addEventListener("change", updateTemplateDestination);
$("role-template-cancel").addEventListener("click", () => $("role-template-dialog").close());
$("role-template-dialog").addEventListener("cancel", event => {
  if ($("role-template-submit").disabled) event.preventDefault();
});
$("role-template-form").addEventListener("submit", async event => {
  event.preventDefault();
  const name = $("role-template-name").value.trim();
  const errorOutput = $("role-template-error");
  if (!name) {
    errorOutput.textContent = "请输入模板名称。";
    $("role-template-name").focus();
    return;
  }
  const toProject = $("role-template-scope").value === "project";
  const destination = toProject ? projectList.find(project => project.id === $("role-template-project").value) : null;
  if (toProject && !destination) {
    errorOutput.textContent = "请选择要保存到的配音项目。";
    return;
  }
  const {emotion, ...direction} = readDirection();
  const template = {
    ...direction, name, language: $("language").value,
    test_line: $("line").value, emotions: emotion ? [emotion] : [],
  };
  const controls = [...event.currentTarget.elements].filter(field => !field.disabled);
  for (const field of controls) field.disabled = true;
  errorOutput.textContent = "";
  try {
    if (destination) {
      await postJson(projectPath(destination.id) + "/templates", template);
      message(`角色模板已存到「${destination.title}」。`);
    } else {
      const created = await postJson("/lab/profiles", {...template, model: $("model").value});
      config.profiles[created.id] = created.profile;
      updateProfiles(created.id);
      message("已保存并切换到新角色模板。");
    }
    $("role-template-dialog").close();
    if (!destination) $("character").focus();
  } catch (error) {
    errorOutput.textContent = error.message;
  } finally {
    for (const field of controls) field.disabled = false;
  }
});

$("copy-writer-prompt").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(writerPrompt(Object.keys(projectView?.voices ?? {})));
    message("已复制 JSON 结构提示词。把剧本粘贴到提示词末尾即可。");
  } catch (error) {
    message(error.message, true);
  }
});
$("load-project-example").addEventListener("click", async () => {
  const id = projectId;
  try {
    const example = await api("/assets/dialogue-example.json");
    if (id === projectId) {
      $("voice-json").value = JSON.stringify(example, null, 2);
      $("language").value = "Chinese";
      $("voice-json").focus();
    }
  } catch (error) {
    if (id === projectId) message(error.message, true);
  }
});
studioReady.then(async () => {
  if (!config) return;
  projectList = await api("/lab/projects");
  $("new-project").disabled = false;
  updateProjectsNav();
  const params = new URLSearchParams(location.search);
  const id = params.get("project");
  if (projectList.some(project => project.id === id)) await openProject(id);
  else if (params.get("mode") === "journey") await openProject(undefined, {journey: true});
  else if (params.get("mode") === "clone") await openProject(undefined, {clone: true});
  else setLibraryProject();
}).catch(error => { $("project-status").textContent = error.message; });

function operationPath(target) {
  const path = projectPath(target.id);
  return target.batchId ? path + "/batches/" + target.batchId : path;
}

function actionTrigger(surface, target) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "file-actions";
  button.append(fluentIcon("more-horizontal"));
  button.setAttribute("aria-label", target.title + "的文件操作");
  button.setAttribute("aria-haspopup", "menu");
  button.setAttribute("aria-expanded", "false");
  button.addEventListener("click", () => {
    if (menuTrigger === button) {
      closeFileMenu(true);
      return;
    }
    const bounds = button.getBoundingClientRect();
    openFileMenu(button, target, bounds.left, bounds.bottom + 4);
  });
  surface.addEventListener("contextmenu", event => {
    event.preventDefault();
    openFileMenu(button, target, event.clientX, event.clientY);
  });
  return button;
}

function closeFileMenu(restoreFocus = false) {
  if (!menuTrigger) return;
  menuTrigger.setAttribute("aria-expanded", "false");
  if (restoreFocus && menuTrigger.isConnected) menuTrigger.focus({preventScroll: true});
  menuTrigger = undefined;
  $("project-menu").hidden = true;
}

function openFileMenu(trigger, target, x, y) {
  closeFileMenu();
  const menu = $("project-menu");
  const rename = document.createElement("button");
  rename.type = "button";
  setIconLabel(rename, "edit", "重命名");
  rename.disabled = Boolean(target.busy);
  rename.addEventListener("click", () => openOperation(trigger, target, false));
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "operation-danger";
  setIconLabel(remove, "delete", "删除" + target.kind);
  remove.disabled = Boolean(target.busy);
  remove.addEventListener("click", () => openOperation(trigger, target, true));
  menu.replaceChildren(rename);
  if (target.showSource) {
    const source = document.createElement("button");
    source.type = "button";
    source.textContent = "查看原始 JSON";
    source.addEventListener("click", () => {
      closeFileMenu();
      target.showSource();
    });
    menu.append(source);
  }
  if (target.hasAudio) {
    const download = document.createElement("a");
    download.href = operationPath(target) + "/download";
    download.download = "";
    setIconLabel(download, "arrow-download", "下载 WAV 压缩包");
    download.addEventListener("click", () => closeFileMenu(true));
    menu.append(download);
  }
  menu.append(remove);
  for (const item of menu.children) item.setAttribute("role", "menuitem");
  menu.hidden = false;
  menu.style.left = Math.max(6, Math.min(x, innerWidth - menu.offsetWidth - 6)) + "px";
  menu.style.top = Math.max(6, Math.min(y, innerHeight - menu.offsetHeight - 6)) + "px";
  menuTrigger = trigger;
  trigger.setAttribute("aria-expanded", "true");
  (menu.querySelector("button:enabled, a") ?? menu).focus({preventScroll: true});
}

function openOperation(trigger, target, deleting) {
  closeFileMenu();
  operation = {trigger, target, deleting};
  $("operation-title").textContent = deleting ? "删除" + target.kind : "重命名" + target.kind;
  const description = $("operation-description");
  description.hidden = !deleting;
  description.textContent = target.batchId
    ? "要永久删除「" + target.title + "」及其音频和原始 JSON 吗？删除后无法恢复。"
    : "要永久删除「" + target.title + "」及其中的配音、声线和文件吗？删除后无法恢复。";
  $("operation-name-label").hidden = deleting;
  const editingProject = !deleting && !target.batchId;
  if (editingProject) showProjectAppearance($("operation-name-label"), target);
  else $("project-appearance").hidden = true;
  const name = $("operation-name");
  name.required = !deleting;
  name.value = target.title;
  $("operation-error").textContent = "";
  const submit = $("operation-submit");
  submit.classList.toggle("operation-danger", deleting);
  submit.textContent = deleting ? "删除" : "保存";
  showProjectDialog(false);
  if (deleting) $("operation-cancel").focus();
  else {
    name.focus();
    name.select();
  }
}

$("project-menu").tabIndex = -1;
$("project-menu").addEventListener("keydown", event => {
  if (event.key === "Escape" || event.key === "Tab") {
    if (event.key === "Escape") event.preventDefault();
    closeFileMenu(true);
    return;
  }
  if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const items = [...$("project-menu").querySelectorAll("button:enabled, a")];
  if (!items.length) return;
  const index = items.indexOf(document.activeElement);
  const offset = event.key === "ArrowUp" ? -1 : 1;
  const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 :
    (index + offset + items.length) % items.length;
  items[next].focus();
});
document.addEventListener("pointerdown", event => {
  if (menuTrigger && !menuTrigger.contains(event.target) && !$("project-menu").contains(event.target)) {
    closeFileMenu();
  }
});
window.addEventListener("resize", () => closeFileMenu());
window.addEventListener("scroll", () => closeFileMenu(), {passive: true});

$("operation-cancel").addEventListener("click", () => $("project-operation").close());
$("project-operation").addEventListener("cancel", event => {
  if ($("operation-submit").disabled || $("project-create-submit").disabled) event.preventDefault();
});
$("project-operation").addEventListener("close", () => {
  if (operation?.trigger.isConnected) operation.trigger.focus({preventScroll: true});
  operation = undefined;
});
$("operation-form").addEventListener("submit", async event => {
  event.preventDefault();
  const {target, deleting} = operation;
  const submit = $("operation-submit");
  const cancel = $("operation-cancel");
  const title = $("operation-name").value.trim();
  if (!deleting && !title) {
    $("operation-error").textContent = "请输入名称。";
    return;
  }
  const picker = $("project-appearance");
  const details = !deleting && !target.batchId ? projectAppearance(event.currentTarget) : {};
  submit.disabled = cancel.disabled = picker.disabled = true;
  $("operation-error").textContent = "";
  const path = operationPath(target);
  let updated;
  try {
    if (deleting) {
      await api(path, {method: "DELETE"});
    } else {
      updated = await api(path, {method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({title, ...details})});
    }
  } catch (error) {
    $("operation-error").textContent = error.message;
    return;
  } finally {
    submit.disabled = cancel.disabled = picker.disabled = false;
  }
  $("project-operation").close();
  if (target.batchId) {
    await refreshProject(target.id).catch(error => message(error.message, true));
  } else if (deleting) {
    projectList = projectList.filter(project => project.id !== target.id);
    if (projectId === target.id) await openProject(undefined);
    else updateProjectsNav();
    drafts.delete(target.id);
  } else {
    Object.assign(projectList.find(project => project.id === target.id), updated);
    if (projectId === target.id) $("workspace-title").textContent = updated.title;
    updateProjectsNav();
    $("project-list").querySelector(`[data-project-id="${CSS.escape(target.id)}"] .file-actions`)
      ?.focus({preventScroll: true});
  }
});
