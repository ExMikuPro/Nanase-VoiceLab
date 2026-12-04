const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("voicelabBootstrap", {
  onStep: callback => ipcRenderer.on("bootstrap:step", (_event, data) => callback(data)),
  onLog: callback => ipcRenderer.on("bootstrap:log", (_event, line) => callback(line)),
});
