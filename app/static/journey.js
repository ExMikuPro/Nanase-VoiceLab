const $ = id => document.getElementById(id);
let buttons = [], timer, generation = 0, busy = false;
let readingFiles = false;
let clipButton;
let submittedScript, timelineCues = [];
const stagedFiles = new Map();
const fileLabels = {script: "台本", manifest: "时长清单"};
const storageKey = "voicelab-journey-job";
async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "请检查 JSON 格式、ID、台词及帧数。");
  }
  return response.json();
}
function message(text, bad=false) {
  $("message").textContent=text;
  $("message").classList.toggle("error",bad);
}
function stamp(frame, fps) {
  const seconds=frame/fps;
  return Math.floor(seconds/60)+":"+(seconds%60).toFixed(2).padStart(5,"0");
}
const choiceKey = "voicelab-journey-audition";
const narrators = new Map();
let catalog = null, choice = null;
const auditionStyles = [];
let syncComparisonChoice = () => {};

function selectVoice(style) {
  choice = style;
  const reference = style && narrators.get(style.id) === style;
  $("voice-source").value = reference ? style.id : "design";
  $("design-controls").hidden = Boolean(reference);
  $("reference-controls").hidden = !reference;
  const preview = $("reference-controls").querySelector("audio");
  if (reference) {
    if (preview.getAttribute("src") !== style.url) preview.src = style.url;
    preview.setAttribute("aria-label", "试听" + style.name + "原声");
  } else {
    preview.pause();
  }
  if (style && !reference) {
    $("voice").value = style.instruct;
    $("model").value = style.model;
  }
  if (style) {
    localStorage.setItem(choiceKey, style.url);
  } else {
    localStorage.removeItem(choiceKey);
  }
  $("chosen-voice").hidden = !style;
  $("chosen-voice").textContent = style ? "已选用 · "+style.name : "";
  if ($("audition-status")) $("audition-status").textContent = style ? "下次开始配音时将使用「"+style.name+"」。" : "";
  if (catalog && $("audition-summary")) $("audition-summary").textContent = catalog.styles.length+" 个候选 · 剧本原文试音";
  syncComparisonChoice(style);
  for (const card of $("candidates")?.children ?? []) {
    const selected = card.dataset.id === style?.id;
    card.classList.toggle("selected", selected);
    const button = card.querySelector("button");
    button.setAttribute("aria-pressed", String(selected));
    button.textContent = selected ? "已选用" : "选用";
  }
}
$("voice-source").addEventListener("change", () => {
  const reference = narrators.get($("voice-source").value);
  selectVoice(reference || null);
  if (!reference) localStorage.setItem(choiceKey, "design");
});
function openAuditionSection() {
  const id = location.hash.slice(1);
  if ((id === "auditions" || id === "natural") && $(id)) {
    $(id).open = true;
    $(id).scrollIntoView();
  }
}
window.addEventListener("hashchange",openAuditionSection);

async function initAuditions() {
  openAuditionSection();
  if (!$("candidates")) return;
  catalog = await api("/audition-audio/catalog.json");
  $("passage").textContent = "第一集试音原文　"+catalog.text;
  for (const style of catalog.styles) {
    style.model = catalog.model;
    auditionStyles.push(style);
    const card = document.createElement("section");
    card.className = "candidate";
    card.dataset.id = style.id;
    const head = document.createElement("header");
    const name = document.createElement("h3");
    name.textContent = style.name;
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("aria-label", "选用"+style.name);
    button.textContent = "选用";
    button.onclick = () => selectVoice(style);
    head.append(name,button);
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.preload = "metadata";
    audio.src = style.url;
    audio.setAttribute("aria-label","试听"+style.name);
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "声音提示词";
    const prompt = document.createElement("p");
    prompt.textContent = style.instruct;
    details.append(summary,prompt);
    card.append(head,audio,details);
    $("candidates").append(card);
  }
}
for (const id of ["voice","model"]) $(id).addEventListener("input",()=>{
  if(choice) selectVoice(null);
});
document.addEventListener("play",event=>{
  if(event.target.tagName==="AUDIO"){
    for(const player of document.querySelectorAll("audio")) if(player!==event.target) player.pause();
  }
},true);
async function submitEdit(parent, cueId, text, token, mode) {
  const result = await api("/lab/journey/"+parent+"/edits", {
    method: "POST", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({cueId, text, mode})
  });
  if (token === generation) await watch(result.id, ++generation);
}

function editButton(key, token, cue, label, mode) {
  const isReading = mode === "pronunciation";
  const action = isReading ? "改读音" : "改字幕";
  const original = isReading ? cue.ttsText : cue.text;
  const edit = document.createElement("button");
  edit.type = "button";
  edit.className = "secondary edit-cue";
  edit.textContent = action;
  edit.setAttribute("aria-label", action+" "+cue.id);
  edit.disabled = true;
  edit.onclick = () => {
    if (busy || $("rows").querySelector("textarea")) return;
    const field = document.createElement("textarea");
    field.setAttribute("aria-label", (isReading ? "配音读法 " : "画面字幕 ")+cue.id);
    field.value = original;
    field.rows = 2;
    label.replaceWith(field);
    edit.disabled = true;
    field.focus();
    let committing = false;
    function close() {
      field.onblur = null;
      field.replaceWith(label);
      edit.disabled = false;
    }
    async function commit() {
      if (committing || token !== generation) return;
      const value = field.value.trim();
      if (value === original) { close(); return; }
      if (!value) {
        field.setCustomValidity("请输入台词");
        field.reportValidity();
        return;
      }
      committing = true;
      busy = true;
      updateImportControls();
      field.readOnly = true;
      field.onblur = null;
      message("正在保存 "+cue.id+(isReading ? " 的读法…" : " 的字幕…"));
      try {
        await submitEdit(key, cue.id, value, token, mode);
      } catch (error) {
        message(error.message, true);
        committing = false;
        field.readOnly = false;
        field.focus();
        field.onblur = commit;
      } finally {
        busy = false;
        updateImportControls();
      }
    }
    field.oninput = () => field.setCustomValidity("");
    field.onblur = commit;
    field.onkeydown = event => {
      if (event.isComposing || event.keyCode === 229 || committing) return;
      if (event.key === "Escape") {event.preventDefault(); close(); edit.focus();}
      if (event.key === "Enter" && !event.shiftKey) {event.preventDefault(); commit();}
    };
  };
  return edit;
}

function updatePackageLink() {
  const link = $("zip");
  const format = $("package-format").value;
  if (link.dataset.base) link.href = link.dataset.base + "?format=" + format;
  link.download = "materials-" + format + ".zip";
}
$("package-format").addEventListener("change", updatePackageLink);

function jobUrl(key) {
  const url = new URL(location.href);
  url.searchParams.set("job", key);
  return url;
}

async function watch(key, token, focusResult = false) {
  const base="/lab/journey/"+key;
  const plan=await api(base+"/plan");
  if(token!==generation) return;
  history.replaceState(null, "", jobUrl(key));
  localStorage.setItem(storageKey,key);
  const priorNarrator = narrators.get(plan.voiceId);
  if(!choice && priorNarrator && !localStorage.getItem(choiceKey)){
    selectVoice(priorNarrator);
  }else if(!choice && !plan.voiceId){
    $("voice").value=plan.instruct;
    $("model").value=plan.model;
    if (plan.voiceSeed!=null) {
      const prior=auditionStyles.find(s=>s.seed===plan.voiceSeed && s.instruct===plan.instruct && s.model===plan.model);
      if(prior) selectVoice(prior);
    }
  }
  $("revision-tools").hidden = !plan.edit;
  $("retry-edit").hidden = true;
  if (plan.edit) $("parent-job").href = jobUrl(plan.edit.parentJob);
  $("timeline").hidden=false;
  $("exports").hidden=true;
  $("clip").pause(); $("clip").hidden=true;
  clipButton = null;
  $("track").pause();
  $("episode").textContent=plan.episode;
  if (focusResult) $("episode").focus();
  $("summary").textContent=plan.cues.length+" 句 · "+plan.fps+" fps · "+stamp(plan.totalFrames,plan.fps)+(plan.voiceName?" · "+plan.voiceName:"");
  $("progress").max=plan.cues.length;
  $("progress").hidden=false;
  const rows=document.createDocumentFragment();
  buttons=plan.cues.map(cue=>{
    const row=document.createElement("tr");
    row.setAttribute("role", "row");
    row.dataset.cueId = cue.id;
    const line=row.insertCell();
    const label=document.createElement("span");
    label.textContent=cue.text;
    line.append(label, editButton(key, token, cue, label, "subtitle"));
    const small=document.createElement("small");small.textContent=cue.chapter+" · "+cue.id;line.append(small);
    const reading=row.insertCell();
    reading.className="reading";
    const spoken=document.createElement("span");
    spoken.textContent=cue.ttsText;
    reading.append(spoken, editButton(key, token, cue, spoken, "pronunciation"));
    row.insertCell().textContent=stamp(cue.start,plan.fps)+" – "+stamp(cue.start+cue.durationFrames,plan.fps);
    row.insertCell().textContent=cue.durationFrames;
    const play=document.createElement("button");
    play.disabled=true;play.textContent="试听";play.setAttribute("aria-label","试听 "+cue.id);
    play.onclick=async()=>{
      const player = $("clip");
      if (clipButton === play && !player.paused) {
        player.pause();
        return;
      }
      $("track").pause();
      player.hidden = false;
      const clipUrl = base+"/clips/"+cue.id;
      if (clipButton !== play) {
        if (clipButton) setClipPlaying(clipButton, false);
        clipButton = play;
        player.src = clipUrl;
      }
      try { await player.play(); }
      catch(error){if (clipButton === play) message(error.message,true);}
    };
    row.insertCell().append(play);rows.append(row);return play;
  });
  const headings = $("timeline").querySelectorAll("th");
  for (const row of rows.children) {
    for (const cell of row.cells) {
      cell.setAttribute("role", "cell");
      const heading = document.createElement("small");
      heading.className = "cue-field";
      heading.setAttribute("aria-hidden", "true");
      heading.textContent = headings[cell.cellIndex].textContent;
      cell.prepend(heading);
    }
  }
  $("rows").replaceChildren(rows);
  timelineCues = plan.cues;
  if (focusResult) submittedScript = stagedFiles.get("script");
  updateCueSearch();
  async function poll(){
    if(token!==generation) return;
    try{
      const state=await api(base);
      if(token!==generation) return;
      $("progress").value=state.done;
      buttons.forEach((button,i)=>button.disabled=i>=state.done);
      if(state.status==="complete"){
        const file=base+"/files/";
        const manifest=await api(file+"audio-manifest.json");
        if(token!==generation) return;
        $("track").src=file+"narration.wav";$("wav").href=$("track").src;
        $("zip").dataset.base=file+"materials.zip";updatePackageLink();$("exports").hidden=false;
        manifest.clips.forEach((clip,i)=>{
          if(clip.seed != null) {
            const tag = document.createElement("small");
            tag.textContent = "种子 "+clip.seed;
            buttons[i].parentElement.append(tag);
          }
          if(clip.tempo>1.4){
            const tag=document.createElement("small");
            tag.textContent="加速 "+clip.tempo.toFixed(2)+"×";
            buttons[i].parentElement.append(tag);
          }
        });
        $("rows").querySelectorAll(".edit-cue").forEach(b => b.disabled=false);
        message((plan.edit ? plan.edit.cueId+(plan.edit.mode==="subtitle" ? " 字幕已更新 · " : " 已重配 · ") : "配音完成 · ")+state.total+" 句"+(state.accelerated?" · "+state.accelerated+" 句加速超过 1.4 倍，已在表中标记":""));
      }else if(state.status==="failed"){
        message((state.current?state.current+" · ":"")+state.error, true);
        if (plan.edit) {
          const retry = $("retry-edit");
          retry.hidden = false;
          retry.disabled = false;
          retry.onclick = async () => {
            retry.disabled = true;
            try {
              const cue = plan.cues.find(c => c.id === plan.edit.cueId);
              const mode = plan.edit.mode || "dialogue";
              const text = mode === "pronunciation" ? cue.ttsText : cue.text;
              await submitEdit(plan.edit.parentJob, cue.id, text, token, mode);
            } catch (error) {message(error.message, true); retry.disabled = false;}
          };
        }
      }else{
        message("已完成 "+state.done+" / "+state.total+" 句 · 正在生成 "+(state.current||"第一句"));
        timer=setTimeout(poll,1000);
      }
    }catch(error){if(token===generation){message("正在重新连接 · "+error.message,true);timer=setTimeout(poll,3000);}}
  }
  await poll();
}
function updateImportControls() {
  $("start-journey").disabled = busy || readingFiles || $("voice-source").disabled || !stagedFiles.size;
  $("files").disabled = busy || readingFiles;
  $("import-status").textContent = busy ? "正在提交…" :
    readingFiles ? "正在读取 JSON…" :
    $("voice-source").disabled ? "正在加载音色选项…" :
    stagedFiles.size ? "确认旁白音色后即可开始配音。" : "选择文件以开始。";
  for (const button of $("import-files").querySelectorAll("button")) {
    button.disabled = busy || readingFiles;
  }
}

function updateCueSearch() {
  const search = $("cue-search");
  const script = stagedFiles.get("script");
  const showPreview = script && script !== submittedScript;
  const cues = showPreview
    ? script.data.scenes.flatMap(scene => Array.isArray(scene?.cues) ? scene.cues : [])
    : timelineCues;
  search.disabled = !cues.length;
  const query = search.disabled ? "" : search.value.trim().toLowerCase();
  const matches = text => typeof text === "string" && text.toLowerCase().includes(query);
  const preview = $("cue-search-preview");
  const items = document.createDocumentFragment();
  let count = 0;
  if (query && showPreview) {
    for (const cue of cues) {
      const readingMatches = matches(cue?.ttsText);
      if (!matches(cue?.text) && !readingMatches) continue;
      const item = document.createElement("li");
      item.textContent = cue.text || cue.ttsText;
      if (readingMatches && cue.text && cue.ttsText !== cue.text) {
        const reading = document.createElement("small");
        reading.textContent = "配音读法 · " + cue.ttsText;
        item.append(reading);
      }
      items.append(item);
      count++;
    }
  }
  for (const [index, row] of [...$("rows").children].entries()) {
    const cue = timelineCues[index];
    row.hidden = Boolean(query && !showPreview && !matches(cue.text) && !matches(cue.ttsText));
    if (query && !showPreview && !row.hidden) count++;
  }
  preview.hidden = !items.childElementCount;
  preview.replaceChildren(items);
  $("cue-search-results").hidden = !query;
  $("cue-search-jump").hidden = Boolean(showPreview || !count);
  $("cue-search-status").textContent = query ? (count ? "找到 " + count + " 句台词" : "未找到匹配的台词") : "";
}

$("cue-search").addEventListener("input", updateCueSearch);
$("cue-search").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) event.preventDefault();
});

function renderStagedFiles() {
  const list = $("import-files");
  list.replaceChildren();
  for (const [kind, {name}] of stagedFiles) {
    const item = document.createElement("li");
    const info = document.createElement("div");
    const type = document.createElement("small");
    type.textContent = fileLabels[kind];
    info.append(type, name);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "secondary";
    remove.textContent = "移除";
    remove.setAttribute("aria-label", "移除"+fileLabels[kind]);
    remove.onclick = () => {
      stagedFiles.delete(kind);
      $("importError").textContent = "";
      renderStagedFiles();
      (list.querySelector("button") || $("files")).focus();
    };
    item.append(info, remove);
    list.append(item);
  }
  updateImportControls();
  updateCueSearch();
}

async function stageFiles(files) {
  if (busy || readingFiles || !files.length) return;
  readingFiles = true;
  updateImportControls();
  $("importError").textContent = "";
  try {
    const selected = new Map();
    for (const file of files) {
      const content = await file.text();
      let data;
      try {
        data = JSON.parse(content.replace(/^\uFEFF/, ""));
      } catch {
        throw new Error(file.name+" 不是有效的 JSON");
      }
      const kind = Array.isArray(data?.scenes) ? "script" : Array.isArray(data?.clips) ? "manifest" : "";
      if (!kind) throw new Error(file.name+" 缺少 scenes 或 clips");
      if (selected.has(kind)) throw new Error("每次请选择一份"+fileLabels[kind]);
      selected.set(kind, {name: file.name, data});
    }
    for (const [kind, file] of selected) stagedFiles.set(kind, file);
    renderStagedFiles();
  } catch (error) {
    $("importError").textContent = error.message;
  } finally {
    readingFiles = false;
    $("files").value = "";
    updateImportControls();
  }
}

$("journey-setup").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy || $("start-journey").disabled) return;
  busy=true;
  updateImportControls();
  $("importError").textContent="";
  try{
    const body = {};
    if (choice && narrators.get(choice.id) === choice) {
      body.voiceId = choice.id;
    } else {
      body.model = $("model").value;
      body.instruct = $("voice").value.trim();
      if(choice && choice.instruct===body.instruct && choice.model===body.model) body.voiceSeed=choice.seed;
      if(!body.instruct) throw new Error("请先填写旁白声音指导");
    }
    for (const [kind, {data}] of stagedFiles) body[kind] = data;
    const result=await api("/lab/journey",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    clearTimeout(timer);
    await watch(result.id,++generation,true);
  }catch(error){$("importError").textContent=error.message;}
  finally{busy=false;updateImportControls();}
});
$("files").onchange=e=>stageFiles([...e.target.files]);
const drop=$("drop");
for(const event of ["dragenter","dragover"])drop.addEventListener(event,e=>{e.preventDefault();drop.classList.add("over");});
drop.ondragleave=e=>{if (!drop.contains(e.relatedTarget)) drop.classList.remove("over");};
drop.ondrop=e=>{e.preventDefault();drop.classList.remove("over");stageFiles([...e.dataTransfer.files]);};
$("track").onplay=()=>$("clip").pause();
function setClipPlaying(button, playing) {
  const row = button.closest("tr");
  const action = playing ? "暂停" : "试听";
  row.classList.toggle("playing", playing);
  button.textContent = action;
  button.setAttribute("aria-label", action+" "+row.dataset.cueId);
}
for (const event of ["playing", "pause", "ended"]) {
  $("clip").addEventListener(event, () => {
    if (clipButton) setClipPlaying(clipButton, !$("clip").paused && !$("clip").ended);
  });
}
async function init(){
  const cfg=await api("/lab/config");
  for (const voice of cfg.narrators) {
    narrators.set(voice.id, voice);
    $("voice-source").add(new Option(voice.name + " · 固定参考音色", voice.id));
  }
  $("model").replaceChildren(...cfg.models.map(k=>new Option(k,k)));$("model").value=cfg.default;$("model").disabled=false;
  try {await initAuditions();}
  catch(error){$("audition-status").textContent="试音列表加载失败："+error.message;}
  try {
    const comparison = await api("/audition-audio/natural.json");
    syncComparisonChoice = setupNaturalAuditions(comparison, auditionStyles, selectVoice);
  } catch (error) {
    $("natural-status").textContent = "对比样音加载失败："+error.message;
  }
  const saved = localStorage.getItem(choiceKey);
  const restored = [...narrators.values(), ...auditionStyles].find(s => s.url === saved);
  if (restored || !saved) selectVoice(restored || null);
  $("voice-source").disabled = false;
  updateImportControls();
  const last=new URLSearchParams(location.search).get("job") || localStorage.getItem(storageKey);
  if(last)await watch(last,++generation);
}
init().catch(error=>{
  if ($("voice-source").disabled) $("import-status").textContent = "音色加载失败，请刷新后重试。";
  message(error.message,true);
});
