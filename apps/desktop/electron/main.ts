// Electron main process: window, tray, service supervisor, IPC (README_ELECTRON_APP §4-6).
// Holds no simulation state; every number on screen comes from the local town service.
import { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, powerSaveBlocker, session, shell, Tray } from "electron";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { ApiPath, CH, ControlArgs, QuitArgs } from "./ipc";
import { type Settings, TownService } from "./services";

const CSP =
  "default-src 'self'; connect-src 'self' ws://127.0.0.1:* http://127.0.0.1:*; script-src 'self'; " +
  "style-src 'self' 'unsafe-inline'; img-src 'self' data:";

function arg(name: string): string | undefined {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
}
const flag = (name: string) => process.argv.includes(`--${name}`);
// --display: the town PC's own screen (python -m mas.lab start): full screen, pixel view, no sleep
const DISPLAY = flag("display");

function loadSettings(): Settings {
  const repo = resolve(arg("repo") ?? join(__dirname, "../../../.."));
  const file = join(app.getPath("userData"), "settings.json");
  const saved = existsSync(file) ? (JSON.parse(readFileSync(file, "utf8")) as Partial<Settings>) : {};
  const venvPython = join(repo, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  return {
    python: arg("python") ?? saved.python ?? (existsSync(venvPython) ? venvPython : "python3"),
    repo,
    config: arg("config") ?? saved.config ?? "configs/towns/town-a.yaml",
    db: arg("db") ?? saved.db,
    apiPort: Number(arg("api-port") ?? saved.apiPort ?? 8101),
    keepRunningOnClose: saved.keepRunningOnClose ?? true,
    extraArgs: saved.extraArgs ?? [],
    network: flag("network") || (saved.network ?? false),
    runId: arg("run-id") ?? saved.runId,
    autostart: flag("autostart") || (saved.autostart ?? false),
    autoRestart: saved.autoRestart ?? true,
  };
}

let win: BrowserWindow | null = null;
let tray: Tray | null = null;
let quitting = false;
let service: TownService;

function trayIcon(): Electron.NativeImage {
  const size = 16;
  const buf = Buffer.alloc(size * size * 4);
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const inside = (x - 7.5) ** 2 + (y - 7.5) ** 2 < 49;
      buf.set(inside ? [178, 114, 0, 255] : [0, 0, 0, 0], (y * size + x) * 4); // BGRA
    }
  return nativeImage.createFromBitmap(buf, { width: size, height: size });
}

function createWindow(): void {
  if (win) { win.show(); win.focus(); return; }
  win = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1280,
    minHeight: 800,
    title: "MAS town",
    show: false,
    fullscreen: DISPLAY,
    autoHideMenuBar: DISPLAY,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: join(__dirname, "../preload/index.js"),
    },
  });
  win.once("ready-to-show", () => win?.show());
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (e) => e.preventDefault());
  win.loadFile(join(__dirname, "../renderer/index.html"));
  win.on("close", async (e) => {
    if (quitting) return;
    e.preventDefault();
    const settings = loadSettings();
    let keep = settings.keepRunningOnClose;
    if (service.state.state === "ready" || service.state.state === "attached") {
      const { response } = await dialog.showMessageBox(win!, {
        type: "question",
        buttons: ["Keep running in the background", "Stop the town and quit"],
        defaultId: keep ? 0 : 1,
        message: "Keep the town running in the background?",
        detail: "The town keeps simulating without the window. Open the app again (or use the tray icon) to watch it.",
      });
      keep = response === 0;
    }
    if (keep) { win?.hide(); return; }
    await service.stopTown();
    quitting = true;
    app.quit();
  });
  win.on("closed", () => { win = null; });
}

function createTray(): void {
  tray = new Tray(trayIcon());
  tray.setToolTip("MAS town");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "Open", click: () => createWindow() },
      { label: "Quit (town keeps running)", click: () => { quitting = true; app.quit(); } },
      { label: "Stop the town and quit", click: async () => { await service.stopTown(); quitting = true; app.quit(); } },
    ]),
  );
  tray.on("click", () => createWindow());
}

function registerIpc(): void {
  ipcMain.handle(CH.apiGet, async (_e, raw: unknown) => {
    const path = ApiPath.parse(raw);
    const res = await service.request(path);
    if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
    return res.json();
  });
  ipcMain.handle(CH.control, async (_e, raw: unknown) => {
    const { action, reason } = ControlArgs.parse(raw);
    const res = await service.request(`/control/${action}`, { method: "POST", body: JSON.stringify(reason ? { reason } : {}) });
    if (!res.ok) throw new Error(`control ${action}: HTTP ${res.status}`);
    return res.json();
  });
  // The renderer opens the live stream itself (CSP allows only ws://127.0.0.1:*).
  ipcMain.handle(CH.streamInfo, () => ({ url: `ws://127.0.0.1:${service.port}/stream?token=${encodeURIComponent(service.token)}` }));
  ipcMain.handle(CH.appInfo, () => ({ mode: "town", service: service.state, config: loadSettings().config, display: DISPLAY }));
  ipcMain.handle(CH.appRestart, async () => { await service.start(); return service.state; });
  ipcMain.handle(CH.appQuit, async (_e, raw: unknown) => {
    const { stopTown } = QuitArgs.parse(raw);
    if (stopTown) await service.stopTown();
    quitting = true;
    app.quit();
  });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => createWindow());
  app.on("web-contents-created", (_e, contents) => {
    contents.on("will-attach-webview", (e) => e.preventDefault());
    contents.setWindowOpenHandler(({ url }) => {
      if (url.startsWith("https://")) void shell.openExternal(url);
      return { action: "deny" };
    });
  });
  app.whenReady().then(async () => {
    session.defaultSession.webRequest.onHeadersReceived((details, cb) => {
      cb({ responseHeaders: { ...details.responseHeaders, "Content-Security-Policy": [CSP] } });
    });
    session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
    service = new TownService(loadSettings(), app.getPath("userData"));
    service.onChange((s) => win?.webContents.send(CH.serviceState, s));
    registerIpc();
    createTray();
    createWindow();
    if (DISPLAY) powerSaveBlocker.start("prevent-display-sleep");
    await service.ensure();
    setInterval(() => void service.poll(), 3000);
  });
  // closing every window does not quit: the tray keeps the app (and the town) alive
  app.on("window-all-closed", () => { if (quitting) app.quit(); });
  app.on("before-quit", () => { quitting = true; });
}
