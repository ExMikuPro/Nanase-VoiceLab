let libraryProjectId;
let libraryData = {folders: {}, files: []};
let libraryFolder = "all";
let libraryKind = "";
let librarySequence = 0;
let libraryAction;
let previewSequence = 0;
const librarySelection = new Set();
const kindLabels = {audio: "音频", text: "文本", image: "图片", file: "文件"};
const kindIcons = {audio: "music-note-2", text: "document", image: "image", file: "document"};

function filesPath(id = libraryProjectId) {
  return id === "takes" ? "/lab/take-files" : `/lab/projects/${encodeURIComponent(id)}/files`;
}

function fileNotice(text, error = false) {
  $("file-status").textContent = text;
  $("file-status").classList.toggle("error", error);
}

function setLibraryProject(id) {
  libraryProjectId = id ?? (config.take_files ? "takes" : undefined);
  libraryData = {folders: {}, files: []};
  libraryFolder = "all";
  libraryKind = "";
  librarySelection.clear();
  $("file-search").value = "";
  fileNotice("");
  const supported = Boolean(id && config.project_files);
  $("project-views").hidden = !supported;
  const free = libraryProjectId === "takes";
  $("manage-takes").hidden = !free;
  $(free ? "take-file-slot" : "project-file-slot").append($("project-file-library"));
  const open = (supported || free) && new URLSearchParams(location.search).get("view") === "files";
  showLibrary(open);
}

function showLibrary(open) {
  const url = new URL(location.href);
  if (open) url.searchParams.set("view", "files");
  else url.searchParams.delete("view");
  history.replaceState(null, "", url);
  const free = libraryProjectId === "takes";
  $("studio-view").hidden = open && !free;
  $("history-entries").hidden = open && free;
  $("manage-takes").textContent = open && free ? "返回试音记录" : "批量管理";
  $("manage-takes").setAttribute("aria-pressed", String(open && free));
  $("project-file-library").hidden = !open;
  $("show-project-studio").setAttribute("aria-pressed", String(!open));
  $("show-project-library").setAttribute("aria-pressed", String(open));
  if (open) {
    renderLibrary();
    refreshOpenLibrary(libraryProjectId);
  }
}

async function refreshOpenLibrary(id) {
  if (!id || id !== libraryProjectId || $("project-file-library").hidden) return;
  const sequence = ++librarySequence;
  try {
    const data = await api(filesPath(id));
    if (id !== libraryProjectId || sequence !== librarySequence) return;
    if (JSON.stringify(data) !== JSON.stringify(libraryData)) {
      libraryData = data;
      renderLibrary();
    }
  } catch (error) {
    if (id === libraryProjectId && sequence === librarySequence) fileNotice(error.message, true);
  }
}

function visibleLibraryFiles() {
  const query = $("file-search").value.trim().toLowerCase();
  return libraryData.files.filter(file => {
    if (libraryFolder === "root" && file.folder) return false;
    if (!["all", "root"].includes(libraryFolder) && file.folder !== libraryFolder) return false;
    return (!libraryKind || file.kind === libraryKind) &&
      (!query || `${file.name} ${file.detail}`.toLowerCase().includes(query));
  }).sort((left, right) => right.created.localeCompare(left.created));
}

function fileButton(text, action, icon) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  if (icon) setIconLabel(button, icon, text);
  else button.textContent = text;
  button.addEventListener("click", action);
  return button;
}

function renderLibrary() {
  const folders = [["all", "所有文件"], ["root", "未分类"], ...Object.entries(libraryData.folders)];
  $("file-folders").replaceChildren(...folders.map(([id, name]) => {
    const button = fileButton(name, () => {
      libraryFolder = id;
      librarySelection.clear();
      fileNotice("");
      renderLibrary();
    }, "folder");
    button.classList.replace("secondary", "file-folder");
    button.setAttribute("aria-pressed", String(id === libraryFolder));
    return button;
  }));
  for (const button of $("file-kinds").querySelectorAll("[data-kind]")) {
    button.setAttribute("aria-pressed", String(button.dataset.kind === libraryKind));
  }
  const files = visibleLibraryFiles();
  const visible = new Set(files.map(file => file.id));
  for (const id of librarySelection) if (!visible.has(id)) librarySelection.delete(id);
  $("file-library-title").textContent = folders.find(([id]) => id === libraryFolder)?.[1] ?? "文件库";
  $("file-upload").hidden = libraryProjectId === "takes";
  $("file-kinds").hidden = libraryProjectId === "takes";
  $("file-empty").hidden = files.length > 0;
  $("file-empty").textContent = $("file-search").value || libraryKind ? "没有匹配的文件。" : "这里还没有文件。";
  $("file-rows").replaceChildren(...files.map(renderLibraryFile));
  updateFileSelection(files);
}

function renderLibraryFile(file) {
  const row = document.createElement("article");
  row.className = "file-row";
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.value = file.id;
  checkbox.checked = librarySelection.has(file.id);
  checkbox.setAttribute("aria-label", `选择 ${file.name}`);
  checkbox.addEventListener("change", () => {
    if (checkbox.checked) librarySelection.add(file.id);
    else librarySelection.delete(file.id);
    updateFileSelection(visibleLibraryFiles());
  });
  const info = document.createElement("div");
  info.className = "file-info";
  const name = document.createElement("strong");
  const filename = document.createElement("span");
  filename.textContent = file.name;
  name.append(fluentIcon(kindIcons[file.kind]), filename);
  const detail = document.createElement("small");
  const size = file.size < 1024 ? `${file.size} B` :
    file.size < 1024 * 1024 ? `${(file.size / 1024).toFixed(1)} KB` : `${(file.size / (1024 * 1024)).toFixed(1)} MB`;
  detail.textContent = [kindLabels[file.kind], file.detail, libraryData.folders[file.folder], size].filter(Boolean).join(" · ");
  info.append(name, detail);
  const actions = document.createElement("div");
  actions.className = "file-row-actions";
  if (file.kind !== "file") {
    actions.append(fileButton("预览", () => previewLibraryFile(file), file.kind === "audio" ? "play" : "eye"));
  }
  const download = document.createElement("a");
  download.href = `${filesPath()}/${encodeURIComponent(file.id)}/content`;
  download.download = file.name;
  setIconLabel(download, "arrow-download", "下载");
  actions.append(download);
  actions.append(fileButton("重命名", () => openFileAction("rename", [file]), "edit"));
  row.append(checkbox, info, actions);
  return row;
}

function updateFileSelection(files) {
  const count = librarySelection.size;
  $("file-count").textContent = count ? `已选 ${count} / ${files.length} 个文件` : `${files.length} 个文件`;
  $("file-select-all").checked = count > 0 && count === files.length;
  $("file-select-all").indeterminate = count > 0 && count < files.length;
  $("file-select-all").disabled = files.length === 0;
  $("file-bulk-actions").hidden = count === 0;
}

async function previewLibraryFile(file) {
  const dialog = $("file-preview");
  const body = $("file-preview-body");
  const playback = $("file-preview-playback");
  const url = `${filesPath()}/${encodeURIComponent(file.id)}/content?preview=true`;
  const token = ++previewSequence;
  $("file-preview-title").textContent = file.name;
  $("file-preview-status").textContent = "";
  body.replaceChildren();
  playback.hidden = file.kind !== "audio";
  dialog.showModal();
  if (file.kind === "audio" || file.kind === "image") {
    const media = document.createElement(file.kind === "audio" ? "audio" : "img");
    if (file.kind === "audio") {
      media.controls = true;
      const syncPlayback = () => {
        if (token === previewSequence) {
          setIconLabel(playback, media.paused ? "play" : "pause", media.paused ? "播放" : "暂停");
        }
      };
      for (const event of ["play", "pause", "ended"]) media.addEventListener(event, syncPlayback);
      syncPlayback();
    } else media.alt = file.name;
    media.src = url;
    media.addEventListener("error", () => {
      if (token !== previewSequence) return;
      playback.hidden = true;
      body.textContent = "文件预览失败。";
    });
    body.append(media);
    return;
  }
  body.textContent = "正在读取文件…";
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error("文件预览失败。");
    const text = await response.text();
    if (token !== previewSequence) return;
    const pre = document.createElement("pre");
    pre.textContent = text;
    body.replaceChildren(pre);
  } catch (error) {
    if (token === previewSequence) body.textContent = error.message;
  }
}

function openFileAction(operation, files = []) {
  libraryAction = {id: libraryProjectId, operation, files};
  const name = $("file-operation-name");
  const nameShown = ["rename", "folder"].includes(operation);
  $("file-operation-name-label").hidden = !nameShown;
  name.required = nameShown;
  name.value = operation === "rename" && files.length === 1 ? files[0].name : "";
  const titles = {move: "移动文件", rename: files.length > 1 ? "批量重命名" : "重命名文件",
    delete: "删除文件", folder: "新建文件夹"};
  $("file-operation-title").textContent = titles[operation];
  const descriptions = {
    rename: files.length > 1 ? "输入名称前缀。文件将按当前列表顺序加上序号，原扩展名会保留。" : "",
    delete: `永久删除选中的 ${files.length} 个文件？删除后无法恢复。`,
  };
  const description = $("file-operation-description");
  description.textContent = descriptions[operation] ?? "";
  description.hidden = !description.textContent;
  const destination = $("file-operation-destination");
  destination.hidden = operation !== "move";
  destination.replaceChildren(destination.querySelector("legend"), ...[["", "未分类"], ...Object.entries(libraryData.folders)].map(([id, title], index) => {
    const label = document.createElement("label");
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "destination";
    radio.value = id;
    radio.checked = index === 0;
    label.append(radio, title);
    return label;
  }));
  $("file-operation-error").textContent = "";
  const submit = $("file-operation-submit");
  submit.classList.toggle("operation-danger", operation === "delete");
  submit.textContent = {move: "移动", rename: "保存", delete: "删除", folder: "创建"}[operation];
  $("file-operation").showModal();
  if (nameShown) name.select();
  else if (operation === "delete") $("file-operation-cancel").focus();
}

$("show-project-studio").addEventListener("click", () => showLibrary(false));
$("show-project-library").addEventListener("click", () => showLibrary(true));
$("manage-takes").addEventListener("click", () => showLibrary($("project-file-library").hidden));
$("file-search").addEventListener("input", renderLibrary);
$("file-kinds").addEventListener("click", event => {
  const button = event.target.closest("[data-kind]");
  if (!button) return;
  libraryKind = button.dataset.kind;
  renderLibrary();
});
$("file-select-all").addEventListener("change", event => {
  librarySelection.clear();
  if (event.target.checked) for (const file of visibleLibraryFiles()) librarySelection.add(file.id);
  renderLibrary();
  $("file-select-all").focus();
});
for (const operation of ["move", "rename", "delete"]) {
  $(`file-${operation}`).addEventListener("click", () => {
    openFileAction(operation, visibleLibraryFiles().filter(file => librarySelection.has(file.id)));
  });
}
$("file-new-folder").addEventListener("click", () => openFileAction("folder"));
$("file-preview-close").addEventListener("click", () => $("file-preview").close());
$("file-preview-playback").addEventListener("click", async () => {
  const token = previewSequence;
  const media = $("file-preview-body").querySelector("audio");
  $("file-preview-status").textContent = "";
  if (!media.paused) {
    media.pause();
    return;
  }
  try {
    await media.play();
  } catch (error) {
    if (token === previewSequence && !media.error) $("file-preview-status").textContent = error.message;
  }
});
$("file-preview").addEventListener("close", () => {
  previewSequence++;
  const body = $("file-preview-body");
  body.querySelector("audio")?.pause();
  body.replaceChildren();
});
$("file-operation-cancel").addEventListener("click", () => $("file-operation").close());
$("file-operation").addEventListener("cancel", event => {
  if ($("file-operation-submit").disabled) event.preventDefault();
});
$("file-operation-form").addEventListener("submit", async event => {
  event.preventDefault();
  const {id, operation, files} = libraryAction;
  const submit = $("file-operation-submit");
  const cancel = $("file-operation-cancel");
  const name = $("file-operation-name").value;
  const folder = new FormData(event.currentTarget).get("destination") || null;
  submit.disabled = cancel.disabled = true;
  $("file-operation-error").textContent = "";
  try {
    if (operation === "folder") {
      const created = await postJson(filesPath(id) + "/folders", {name});
      if (id === libraryProjectId) libraryFolder = created.id;
    } else {
      await api(filesPath(id), {method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ids: files.map(file => file.id), operation, name, folder})});
    }
    $("file-operation").close();
    if (id === libraryProjectId) {
      librarySelection.clear();
      if (id === "takes") await historyList();
      else if (operation === "delete") await refreshProject(id);
      await refreshOpenLibrary(id);
      renderLibrary();
      fileNotice(operation === "folder" ? "已创建文件夹。" : `已${{move: "移动", rename: "重命名", delete: "删除"}[operation]} ${files.length} 个文件。`);
    }
  } catch (error) {
    $("file-operation-error").textContent = error.message;
  } finally {
    submit.disabled = cancel.disabled = false;
  }
});

$("file-upload").addEventListener("click", () => $("file-upload-input").click());
$("file-upload-input").addEventListener("change", async event => {
  const id = libraryProjectId;
  const files = [...event.target.files];
  if (!files.length) return;
  const folder = Object.hasOwn(libraryData.folders, libraryFolder) ? libraryFolder : null;
  const path = filesPath(id) + "/upload" + (folder ? `?folder=${encodeURIComponent(folder)}` : "");
  const button = $("file-upload");
  button.disabled = true;
  let saved = 0;
  let error;
  try {
    for (const file of files) {
      if (id === libraryProjectId) fileNotice(`正在上传 ${saved + 1} / ${files.length}…`);
      const body = new FormData();
      body.append("file", file);
      await api(path, {method: "POST", body});
      saved++;
    }
  } catch (failure) {
    error = failure;
  } finally {
    event.target.value = "";
    button.disabled = false;
    if (id === libraryProjectId) {
      await refreshOpenLibrary(id);
      fileNotice(`已上传 ${saved} / ${files.length} 个文件。${error?.message ?? ""}`, Boolean(error));
    }
  }
});
