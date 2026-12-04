import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var uiURL: URL?
    private var workspaceDir: URL!
    private var supportDir: URL!
    private var isBootstrapping = true
    private var pendingDownloadDestinations: [ObjectIdentifier: URL] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMenus()
        setupWindow()
        loadBootstrapPage()
        DispatchQueue.global(qos: .userInitiated).async {
            self.bootstrapAndStart()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        guard let workspaceDir else { return }
        let python = workspaceDir.appendingPathComponent(".venv/bin/python").path
        let service = workspaceDir.appendingPathComponent("scripts/service.py").path
        guard FileManager.default.isExecutableFile(atPath: python),
              FileManager.default.fileExists(atPath: service) else { return }
        let task = Process()
        task.executableURL = URL(fileURLWithPath: python)
        task.arguments = [service, "stop"]
        task.currentDirectoryURL = workspaceDir
        try? task.run()
        task.waitUntilExit()
    }

    private func setupWindow() {
        let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let width = min(1320, max(980, screenFrame.width * 0.85))
        let height = min(880, max(680, screenFrame.height * 0.85))
        let rect = NSRect(x: 0, y: 0, width: width, height: height)

        window = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Nanase VoiceLab"
        window.center()
        window.setFrameAutosaveName("NanaseVoiceLabMainWindow")

        let config = WKWebViewConfiguration()
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")
        webView = WKWebView(frame: rect, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func setupMenus() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "在浏览器中打开", action: #selector(openInBrowser), keyEquivalent: "b")
        appMenu.addItem(withTitle: "重新加载", action: #selector(reloadWebView), keyEquivalent: "r")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出 Nanase VoiceLab", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)

        NSApp.mainMenu = mainMenu
    }

    @objc private func openInBrowser() {
        guard let uiURL else { return }
        NSWorkspace.shared.open(uiURL)
    }

    @objc private func reloadWebView() {
        if let uiURL, !isBootstrapping {
            webView.load(URLRequest(url: uiURL))
        }
    }

    private func loadBootstrapPage() {
        let html = """
        <!doctype html>
        <html lang="zh-Hans">
        <head>
        <meta charset="utf-8">
        <style>
        :root{color:#242c31;background:#f6f5f0;font-family:"Inter","PingFang SC",system-ui,sans-serif}
        body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;box-sizing:border-box}
        .card{width:min(640px,92vw);padding:28px 32px;background:#fffefa;border:1px solid #d4d8ce;border-radius:14px;box-shadow:0 4px 20px #275a4c0d}
        .brand{display:flex;align-items:center;gap:8px;font-size:19px;margin-bottom:14px;letter-spacing:-.04em}
        .brand i{font:32px/1 Georgia;color:#275a4c}
        h1{margin:0 0 8px;font:600 26px/1.3 "Songti SC","Hiragino Mincho ProN",serif}
        p{margin:0 0 16px;color:#536059;font-size:14px;line-height:1.6}
        #step{font-weight:600;color:#275a4c;font-size:14px;margin-bottom:10px}
        pre{margin:0;padding:12px 14px;height:220px;overflow:auto;background:#eef1e9;border:1px solid #d4d8ce;border-radius:8px;font:12px/1.55 "IBM Plex Mono",ui-monospace,monospace;white-space:pre-wrap;word-break:break-word;color:#25332d}
        .err{color:#a42c23}
        </style>
        </head>
        <body>
        <div class="card">
          <div class="brand"><i>∿</i>Nanase <b>VoiceLab</b></div>
          <h1>正在准备本地语音工作站</h1>
          <p>首次启动会自动下载 Python 3.12 与依赖到 <code>~/Library/Application Support/NanaseVoiceLab</code>，之后启动将直接秒开。</p>
          <div id="step">正在检查本地环境…</div>
          <pre id="log"></pre>
        </div>
        <script>
        window.setStep = (text, isError) => {
          const el = document.getElementById("step");
          el.textContent = text;
          el.className = isError ? "err" : "";
        };
        window.appendLog = (text) => {
          const pre = document.getElementById("log");
          pre.textContent += text + "\\n";
          pre.scrollTop = pre.scrollHeight;
        };
        </script>
        </body>
        </html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func uiLog(_ line: String) {
        let escaped = jsonString(line)
        DispatchQueue.main.async {
            self.webView.evaluateJavaScript("window.appendLog && window.appendLog(\(escaped));", completionHandler: nil)
        }
    }

    private func uiStep(_ text: String, isError: Bool = false) {
        let escaped = jsonString(text)
        DispatchQueue.main.async {
            self.webView.evaluateJavaScript("window.setStep && window.setStep(\(escaped), \(isError ? "true" : "false"));", completionHandler: nil)
        }
    }

    private func jsonString(_ str: String) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: [str]),
              let json = String(data: data, encoding: .utf8),
              json.count >= 2 else { return "\"\"" }
        return String(json.dropFirst().dropLast())
    }

    private func bootstrapAndStart() {
        let fm = FileManager.default
        guard let bundledWorkspace = Bundle.main.resourceURL?.appendingPathComponent("workspace"),
              fm.fileExists(atPath: bundledWorkspace.path) else {
            uiStep("安装包缺少内置源码目录，请重新构建应用。", isError: true)
            return
        }

        let appSupport = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        supportDir = appSupport.appendingPathComponent("NanaseVoiceLab", isDirectory: true)
        workspaceDir = supportDir.appendingPathComponent("workspace", isDirectory: true)
        let binDir = supportDir.appendingPathComponent("bin", isDirectory: true)

        do {
            try fm.createDirectory(at: workspaceDir, withIntermediateDirectories: true)
            try fm.createDirectory(at: binDir, withIntermediateDirectories: true)

            uiStep("1/4 · 同步工作站代码到应用数据目录…")
            try syncWorkspacePayload(from: bundledWorkspace, to: workspaceDir)

            uiStep("2/4 · 检查 uv 包管理器…")
            let uvPath = try ensureUV(binDir: binDir)
            uiLog("uv: \(uvPath)")

            uiStep("3/4 · 检查并补全 Python 3.12 与依赖（首次需几分钟）…")
            try ensureVenv(uvPath: uvPath, binDir: binDir)

            if findExecutable("ffmpeg", extraDirs: [binDir.path, "/opt/homebrew/bin", "/usr/local/bin"]) == nil {
                uiLog("提示：未检测到 ffmpeg，声音克隆非 WAV 格式与视频台本对齐需要 ffmpeg（可通过 brew install ffmpeg 安装）。")
            }

            uiStep("4/4 · 正在启动本地语音服务…")
            let url = try startService(binDir: binDir)
            uiURL = url
            isBootstrapping = false
            DispatchQueue.main.async {
                self.webView.load(URLRequest(url: url))
            }
        } catch {
            uiStep("启动失败：\(error.localizedDescription)", isError: true)
            uiLog("错误详情：\(error.localizedDescription)")
        }
    }

    private func syncWorkspacePayload(from src: URL, to dst: URL) throws {
        let fm = FileManager.default
        let versionFile = dst.appendingPathComponent(".app_bundle_version")
        let bundleVersion = (Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "1") + "-" +
            ((try? String(contentsOf: src.appendingPathComponent("uv.lock"), encoding: .utf8).prefix(32)) ?? "")

        let existing = (try? String(contentsOf: versionFile, encoding: .utf8)) ?? ""
        if existing == bundleVersion && fm.fileExists(atPath: dst.appendingPathComponent("app/web.py").path) {
            return
        }

        for item in ["app", "scripts", "models.json", "pyproject.toml", "uv.lock"] {
            let srcItem = src.appendingPathComponent(item)
            let dstItem = dst.appendingPathComponent(item)
            guard fm.fileExists(atPath: srcItem.path) else { continue }
            if fm.fileExists(atPath: dstItem.path) {
                try fm.removeItem(at: dstItem)
            }
            try fm.copyItem(at: srcItem, to: dstItem)
        }

        let srcChars = src.appendingPathComponent("characters")
        let dstChars = dst.appendingPathComponent("characters")
        try fm.createDirectory(at: dstChars, withIntermediateDirectories: true)
        if let entries = try? fm.contentsOfDirectory(at: srcChars, includingPropertiesForKeys: nil) {
            for entry in entries {
                let target = dstChars.appendingPathComponent(entry.lastPathComponent)
                if !fm.fileExists(atPath: target.path) {
                    try fm.copyItem(at: entry, to: target)
                }
            }
        }

        for dir in ["logs", "outputs", "outputs/shione", "outputs/haruka", "outputs/clone"] {
            try fm.createDirectory(at: dst.appendingPathComponent(dir), withIntermediateDirectories: true)
        }

        try bundleVersion.write(to: versionFile, atomically: true, encoding: .utf8)
        uiLog("工作站文件已更新到：\(dst.path)")
    }

    private func findExecutable(_ name: String, extraDirs: [String]) -> String? {
        let fm = FileManager.default
        let envPaths = (ProcessInfo.processInfo.environment["PATH"] ?? "").split(separator: ":").map(String.init)
        for dir in extraDirs + envPaths + ["/opt/homebrew/bin", "/usr/local/bin", "\(NSHomeDirectory())/.local/bin"] {
            let candidate = URL(fileURLWithPath: dir).appendingPathComponent(name).path
            if fm.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return nil
    }

    private func ensureUV(binDir: URL) throws -> String {
        if let found = findExecutable("uv", extraDirs: [binDir.path]) {
            return found
        }
        uiLog("未检测到 uv，正在从 astral.sh 自动下载安装…")
        let cmd = """
        export UV_INSTALL_DIR="\(binDir.path)"
        export UV_NO_MODIFY_PATH=1
        curl -LsSf https://astral.sh/uv/install.sh | sh
        """
        let code = try runStreamingShell(cmd, cwd: workspaceDir, extraBin: binDir.path)
        guard code == 0, let installed = findExecutable("uv", extraDirs: [binDir.path]) else {
            throw NSError(domain: "NanaseVoiceLab", code: 1, userInfo: [NSLocalizedDescriptionKey: "自动安装 uv 失败，请检查网络连接"])
        }
        return installed
    }

    private func ensureVenv(uvPath: String, binDir: URL) throws {
        let fm = FileManager.default
        let stampFile = workspaceDir.appendingPathComponent(".venv/.synced_lock")
        let lockHash = (try? String(contentsOf: workspaceDir.appendingPathComponent("uv.lock"), encoding: .utf8).hashValue) ?? 0
        let expected = String(lockHash)
        let pythonPath = workspaceDir.appendingPathComponent(".venv/bin/python").path

        if fm.isExecutableFile(atPath: pythonPath),
           (try? String(contentsOf: stampFile, encoding: .utf8)) == expected {
            uiLog("Python 环境已就绪，跳过依赖下载。")
            return
        }

        let cmd = "\"\(uvPath)\" sync --locked --python 3.12"
        let code = try runStreamingShell(cmd, cwd: workspaceDir, extraBin: binDir.path)
        guard code == 0, fm.isExecutableFile(atPath: pythonPath) else {
            throw NSError(domain: "NanaseVoiceLab", code: 2, userInfo: [NSLocalizedDescriptionKey: "uv sync 安装 Python 依赖失败"])
        }
        try expected.write(to: stampFile, atomically: true, encoding: .utf8)
    }

    private func startService(binDir: URL) throws -> URL {
        let python = workspaceDir.appendingPathComponent(".venv/bin/python").path
        let service = workspaceDir.appendingPathComponent("scripts/service.py").path
        let code = try runStreamingShell(
            "VOICELAB_OPEN_BROWSER=0 \"\(python)\" \"\(service)\" start",
            cwd: workspaceDir,
            extraBin: binDir.path
        )
        guard code == 0 else {
            throw NSError(domain: "NanaseVoiceLab", code: 3, userInfo: [NSLocalizedDescriptionKey: "本地服务启动失败，请查看 \(workspaceDir.path)/logs/service.log"])
        }
        let stateFile = workspaceDir.appendingPathComponent("logs/service.json")
        let data = try Data(contentsOf: stateFile)
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let uiString = obj["ui"] as? String,
              let url = URL(string: uiString) else {
            throw NSError(domain: "NanaseVoiceLab", code: 4, userInfo: [NSLocalizedDescriptionKey: "无法读取服务端口配置"])
        }
        return url
    }

    private func runStreamingShell(_ command: String, cwd: URL, extraBin: String) throws -> Int32 {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/bash")
        process.arguments = ["-lc", command]
        process.currentDirectoryURL = cwd

        var env = ProcessInfo.processInfo.environment
        let currentPath = env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
        env["PATH"] = "\(extraBin):/opt/homebrew/bin:/usr/local/bin:\(NSHomeDirectory())/.local/bin:\(currentPath)"
        process.environment = env

        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe

        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty, let text = String(data: data, encoding: .utf8) else { return }
            for line in text.split(whereSeparator: \.isNewline) {
                self?.uiLog(String(line))
            }
        }

        try process.run()
        process.waitUntilExit()
        pipe.fileHandleForReading.readabilityHandler = nil
        return process.terminationStatus
    }

    // MARK: - WKUIDelegate (File upload & alerts)

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "好")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "确定")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn)
        }
    }

    // MARK: - WKNavigationDelegate & WKDownloadDelegate

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, preferences: WKWebpagePreferences, decisionHandler: @escaping (WKNavigationActionPolicy, WKWebpagePreferences) -> Void) {
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download, preferences)
            return
        }
        decisionHandler(.allow, preferences)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if !navigationResponse.canShowMIMEType {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.beginSheetModal(for: window) { result in
            if result == .OK, let url = panel.url {
                self.pendingDownloadDestinations[ObjectIdentifier(download)] = url
                completionHandler(url)
            } else {
                completionHandler(nil)
            }
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let dest = pendingDownloadDestinations.removeValue(forKey: ObjectIdentifier(download)) {
            NSWorkspace.shared.activateFileViewerSelecting([dest])
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
