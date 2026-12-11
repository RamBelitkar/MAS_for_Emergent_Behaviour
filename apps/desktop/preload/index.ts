// Preload: the only bridge between the renderer and the rest of the system (README_ELECTRON_APP §4).
// Exposes a small, typed API. No ipcRenderer, fs, child_process or process reaches the renderer.
import { contextBridge, ipcRenderer, type IpcRendererEvent } from "electron";
import type { MasBridge } from "./api";

const CH = {
  apiGet: "mas:api:get",
  control: "mas:control",
  streamInfo: "mas:stream:info",
  appInfo: "mas:app:info",
  appRestart: "mas:app:restart-service",
  appQuit: "mas:app:quit",
  serviceState: "mas:service:state",
} as const;

const bridge: MasBridge = {
  api: { get: (path) => ipcRenderer.invoke(CH.apiGet, path) },
  control: (action, reason) => ipcRenderer.invoke(CH.control, { action, reason }),
  stream: { info: () => ipcRenderer.invoke(CH.streamInfo) },
  app: {
    info: () => ipcRenderer.invoke(CH.appInfo),
    restartService: () => ipcRenderer.invoke(CH.appRestart),
    quit: (stopTown) => ipcRenderer.invoke(CH.appQuit, { stopTown }),
    onServiceState: (fn) => {
      const handler = (_e: IpcRendererEvent, s: unknown) => fn(s as Parameters<typeof fn>[0]);
      ipcRenderer.on(CH.serviceState, handler);
      return () => ipcRenderer.removeListener(CH.serviceState, handler);
    },
  },
};

contextBridge.exposeInMainWorld("mas", bridge);
