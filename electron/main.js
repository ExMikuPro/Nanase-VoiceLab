const { app, BrowserWindow, Menu, shell } = require("electron");
const { spawn, spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createInterface } = require("node:readline");

const isWin = process.platform === "win32";
const usesCuda = isWin || process.platform === "linux";
const iconPath = path.join(__dirname, "build", "icon.png");
let mainWindow;
let uiURL;
let workspaceDir;
let windowsService;
let quitting = false;

function sendStep(text, isError = false) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("bootstrap:step", { text, isError });
  }
}

function sendLog(text) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  for (const line of String(text).split(/\r?\n/)) {
    if (line) mainWindow.webContents.send("bootstrap:log", line);
  }
}

function venvPython(dir) {
  return isWin
    ? path.join(dir, ".venv", "Scripts", "python.exe")
    : path.join(dir, ".venv", "bin", "python");
}

function findExecutable(name, extraDirs = []) {
  const candidates = isWin ? [`${name}.exe`, `${name}.cmd`, name] : [name];
  const envPaths = (process.env.PATH || "").split(path.delimiter).filter(Boolean);
  const common = isWin
    ? [path.join(os.homedir(), ".local", "bin"), path.join(os.homedir(), ".cargo", "bin")]
    : ["/opt/homebrew/bin", "/usr/local/bin", path.join(os.homedir(), ".local", "bin")];

  for (const dir of [...extraDirs, ...envPaths, ...common]) {
    for (const file of candidates) {
      const full = path.join(dir, file);
      if (fs.existsSync(full)) return full;
    }
  }
  return null;
}

function buildEnv(binDir) {
  const sep = path.delimiter;
  const extra = isWin
    ? [binDir, path.join(os.homedir(), ".local", "bin")]
    : [binDir, "/opt/homebrew/bin", "/usr/local/bin", path.join(os.homedir(), ".local", "bin")];
  return {
    ...process.env,
    PATH: [...extra, process.env.PATH || ""].filter(Boolean).join(sep),
    PYTHONUTF8: "1",
  };
}

function runCommand(command, args, { cwd, env, shellMode = false } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd,
      env,
      shell: shellMode,
      windowsHide: isWin,
      stdio: ["ignore", "pipe", "pipe"],
    });
    child.stdout.on("data", chunk => sendLog(chunk.toString("utf8")));
    child.stderr.on("data", chunk => sendLog(chunk.toString("utf8")));
    child.on("error", reject);
    child.on("close", code => resolve(code ?? 1));
  });
}

function copyDir(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    if (entry.name === "__pycache__" || entry.name === ".DS_Store") continue;
    const srcPath = path.join(src, entry.name);
    const dstPath = path.join(dst, entry.name);
    if (entry.isDirectory()) copyDir(srcPath, dstPath);
    else fs.copyFileSync(srcPath, dstPath);
  }
}

function syncWorkspacePayload(bundledSrc, targetDir) {
  fs.mkdirSync(targetDir, { recursive: true });
  const payload = ["app", "scripts", "models.json", "pyproject.toml", "uv.lock"];
  const digest = createHash("sha256");
  function hashEntry(relative) {
    const entry = path.join(bundledSrc, relative);
    if (fs.statSync(entry).isDirectory()) {
      for (const name of fs.readdirSync(entry).sort()) {
        hashEntry(path.join(relative, name));
      }
    } else {
      const bytes = fs.readFileSync(entry);
      digest.update(JSON.stringify([relative, bytes.length])).update(bytes);
    }
  }
  for (const item of [...payload, "characters"]) hashEntry(item);
  const bundleVersion = `${app.getVersion()}-${digest.digest("hex")}`;
  const versionFile = path.join(targetDir, ".app_bundle_version");

  if (fs.existsSync(versionFile) && fs.readFileSync(versionFile, "utf8") === bundleVersion) {
    return;
  }

  for (const item of payload) {
    const src = path.join(bundledSrc, item);
    const dst = path.join(targetDir, item);
    if (!fs.existsSync(src)) continue;
    if (fs.existsSync(dst)) fs.rmSync(dst, { recursive: true, force: true });
    if (fs.statSync(src).isDirectory()) copyDir(src, dst);
    else fs.copyFileSync(src, dst);
  }

  const srcChars = path.join(bundledSrc, "characters");
  const dstChars = path.join(targetDir, "characters");
  fs.mkdirSync(dstChars, { recursive: true });
  for (const entry of fs.readdirSync(srcChars, { withFileTypes: true })) {
    const dst = path.join(dstChars, entry.name);
    if (fs.existsSync(dst)) continue;
    const src = path.join(srcChars, entry.name);
    if (entry.isDirectory()) copyDir(src, dst);
    else fs.copyFileSync(src, dst);
  }

  for (const dir of ["logs", "outputs", "outputs/shione", "outputs/haruka", "outputs/clone"]) {
    fs.mkdirSync(path.join(targetDir, dir), { recursive: true });
  }
  fs.writeFileSync(versionFile, bundleVersion, "utf8");
  sendLog(`工作站源码已同步至：${targetDir}`);
}

async function ensureUV(binDir, env) {
  const existing = findExecutable("uv", [binDir]);
  if (existing) return existing;

  sendLog("未检测到 uv，正在从 astral.sh 自动下载安装…");
  let code;
  if (isWin) {
    code = await runCommand("powershell.exe", [
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
      "$ErrorActionPreference='Stop'; irm https://astral.sh/uv/install.ps1 | iex",
    ], { cwd: workspaceDir, env: { ...env, UV_INSTALL_DIR: binDir, UV_NO_MODIFY_PATH: "1" } });
  } else {
    const sh = `export UV_INSTALL_DIR="${binDir}" UV_NO_MODIFY_PATH=1; curl -LsSf https://astral.sh/uv/install.sh | sh`;
    code = await runCommand("bash", ["-lc", sh], { cwd: workspaceDir, env });
  }

  const installed = findExecutable("uv", [binDir]);
  if (code !== 0 || !installed) {
    throw new Error("自动安装 uv 失败，请检查网络连接。");
  }
  return installed;
}

async function ensureVenv(uvPath, env) {
  const python = venvPython(workspaceDir);
  const stampFile = path.join(workspaceDir, ".venv", ".synced_lock");
  const stamp = createHash("sha256").update(fs.readFileSync(path.join(workspaceDir, "uv.lock"))).digest("hex");

  if (fs.existsSync(python) && fs.existsSync(stampFile) && fs.readFileSync(stampFile, "utf8") === stamp) {
    sendLog("Python 依赖已就绪，跳过同步。");
    return;
  }

  const code = await runCommand(uvPath, ["sync", "--locked", "--python", "3.12"], { cwd: workspaceDir, env });
  if (code !== 0 || !fs.existsSync(python)) {
    throw new Error(`Python 依赖安装失败（${usesCuda ? "NVIDIA CUDA" : "Apple Silicon MLX"}）。`);
  }
  fs.writeFileSync(stampFile, stamp, "utf8");
}

function startWindowsService(env) {
  const logsDir = path.join(workspaceDir, "logs");
  fs.mkdirSync(logsDir, { recursive: true });
  const logPath = path.join(logsDir, "service.log");
  const child = spawn(venvPython(workspaceDir), ["-u", "-m", "scripts.windows_service", "--watch-stdin"], {
    cwd: workspaceDir,
    env,
    windowsHide: true,
    stdio: ["pipe", "pipe", "pipe"],
  });
  windowsService = child;
  child.stdin.on("error", error => {
    if (error.code !== "EPIPE") sendLog(error.message);
  });
  const log = fs.createWriteStream(logPath, { flags: "a" });
  log.on("error", error => sendLog(error.message));
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });

  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      child.kill();
      reject(new Error(`本地 CUDA 服务启动超时，请查看 ${logPath}`));
    }, 60000);
    lines.on("line", line => {
      log.write(line + "\n");
      sendLog(line);
      const ready = /^VOICELAB_READY (http:\/\/127\.0\.0\.1:\d+)$/.exec(line);
      if (ready) {
        clearTimeout(timeout);
        resolve(ready[1]);
      }
    });
    child.stderr.on("data", chunk => {
      log.write(chunk);
      sendLog(chunk.toString("utf8"));
    });
    child.once("error", error => {
      clearTimeout(timeout);
      reject(error);
    });
    child.once("close", code => {
      clearTimeout(timeout);
      windowsService = undefined;
      log.end();
      reject(new Error(`本地 CUDA 服务已退出（${code}），请查看 ${logPath}`));
    });
  });
}

async function startService(env) {
  if (isWin) return startWindowsService(env);
  const python = venvPython(workspaceDir);
  const service = path.join(workspaceDir, "scripts", "service.py");
  const code = await runCommand(python, [service, "start"], {
    cwd: workspaceDir,
    env: { ...env, VOICELAB_OPEN_BROWSER: "0" },
  });
  if (code !== 0) {
    throw new Error(`本地服务启动失败，请查看 ${path.join(workspaceDir, "logs", "service.log")}`);
  }
  const state = JSON.parse(fs.readFileSync(path.join(workspaceDir, "logs", "service.json"), "utf8"));
  return state.ui;
}

async function bootstrap() {
  const binDir = path.join(app.getPath("userData"), "bin");
  fs.mkdirSync(binDir, { recursive: true });
  const env = buildEnv(binDir);

  if (app.isPackaged) {
    workspaceDir = path.join(app.getPath("userData"), "workspace");
    sendStep("1/4 · 同步工作站代码到应用数据目录…");
    syncWorkspacePayload(path.join(process.resourcesPath, "workspace"), workspaceDir);
  } else {
    workspaceDir = path.resolve(__dirname, "..");
    sendLog(`开发模式：使用本地仓库 ${workspaceDir}`);
  }

  sendStep("2/4 · 检查 uv 包管理器…");
  const uvPath = await ensureUV(binDir, env);
  sendLog(`uv: ${uvPath}`);

  sendStep("3/4 · 检查并补全 Python 3.12 与依赖（首次需几分钟）…");
  await ensureVenv(uvPath, env);

  if (!usesCuda && !findExecutable("ffmpeg", [binDir])) {
    sendLog("提示：未检测到 ffmpeg，非 WAV 克隆格式转换与视频对齐功能需要 ffmpeg。");
  }

  sendStep("4/4 · 正在启动本地语音服务…");
  if (quitting) return;
  uiURL = await startService(env);
  if (mainWindow && !mainWindow.isDestroyed()) {
    await mainWindow.loadURL(uiURL);
  }
}

function createWindow() {
  if (app.dock && !app.isPackaged) app.dock.setIcon(iconPath);
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 880,
    minWidth: 900,
    minHeight: 640,
    title: "Nanase VoiceLab",
    icon: iconPath,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });

  const menu = Menu.buildFromTemplate([
    {
      label: "Nanase VoiceLab",
      submenu: [
        { label: "在浏览器中打开", accelerator: "CmdOrCtrl+B", click: () => uiURL && shell.openExternal(uiURL) },
        { label: "重新加载", accelerator: "CmdOrCtrl+R", click: () => uiURL && mainWindow.loadURL(uiURL) },
        { type: "separator" },
        { role: "quit", label: "退出" },
      ],
    },
    { role: "editMenu", label: "编辑" },
    { role: "viewMenu", label: "视图" },
  ]);
  Menu.setApplicationMenu(menu);

  mainWindow.loadFile(path.join(__dirname, "bootstrap.html"));
  mainWindow.webContents.once("did-finish-load", () => {
    bootstrap().catch(err => {
      sendStep(`启动失败：${err.message}`, true);
      sendLog(err.stack || err.message);
    });
  });
}

if (usesCuda && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  if (isWin) app.setAppUserModelId("com.miokobo.nanase-voicelab");
  app.whenReady().then(createWindow);
  app.on("second-instance", () => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });
}

app.on("window-all-closed", () => {
  app.quit();
});

app.on("before-quit", event => {
  if (quitting || !workspaceDir) return;
  quitting = true;
  if (isWin) {
    const child = windowsService;
    if (!child) return;
    event.preventDefault();
    const timeout = setTimeout(() => child.kill(), 8000);
    child.once("close", () => {
      clearTimeout(timeout);
      app.quit();
    });
    child.stdin.end();
    return;
  }
  const python = venvPython(workspaceDir);
  const service = path.join(workspaceDir, "scripts", "service.py");
  if (fs.existsSync(python) && fs.existsSync(service)) {
    spawnSync(python, [service, "stop"], { cwd: workspaceDir, stdio: "ignore" });
  }
});
