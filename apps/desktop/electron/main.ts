// Electron main process: window, tray, service supervisor, IPC (README_ELECTRON_APP §4-6).
// Holds no simulation state; every number on screen comes from the local town service.
import { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, powerSaveBlocker, session, shell, Tray } from "electron";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { ApiPath, CH, ControlArgs, LabCreateArgs, QuitArgs } from "./ipc";
import { Lab, localAddresses, ObserverService, type Role } from "./lab";
import { type Settings, TownService } from "./services";

const CSP =
  "default-src 'self'; connect-src 'self' ws://127.0.0.1:* http://127.0.0.1:*; script-src 'self'; " +
  "style-src 'self' 'unsafe-inline'; img-src 'self' data:";

// Installed app: one fixed data folder, e.g. %APPDATA%\MAS Lab on Windows, ~/.config/MAS Lab on Linux
if (app.isPackaged) app.setPath("userData", join(app.getPath("appData"), "MAS Lab"));

function arg(name: string): string | undefined {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
}
const flag = (name: string) => process.argv.includes(`--${name}`);
// --display: the town PC's own screen (python -m mas.lab start): full screen, pixel view, no sleep
let DISPLAY = flag("display");

// Lab mode (README_INSTALLATION): the installed app, or `--lab` from source. The PC's role comes
// from its imported setup file; with none yet, the window shows the setup screen.
const REPO = resolve(arg("repo") ?? join(__dirname, "../../../.."));
function detectLab(): Lab | null {
  if (!app.isPackaged && !flag("lab")) return null;
  if (app.isPackaged) {
    const exe = join(process.resourcesPath, "mas-node", process.platform === "win32" ? "mas-node.exe" : "mas-node");
    return new Lab(join(app.getPath("userData"), "lab"), [exe], join(process.resourcesPath, "seed"));
  }
  const venv = join(REPO, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const home = resolve(arg("lab-home") ?? join(app.getPath("userData"), "lab"));
  return new Lab(home, [existsSync(venv) ? venv : "python3", join(REPO, "packaging", "mas_node.py")], REPO);
}
const lab = detectLab();
let role: Role | null = null;
let mode: "town" | "setup" | "observer" = "town";
let observer: ObserverService | null = null;

function labSettings(l: Lab, r: Role): Settings {
  return {
    python: l.node[0]!,
    pythonArgs: [...l.node.slice(1), "town"],
    repo: l.home,
    config: r.config,
    db: r.db,
    apiPort: 8101,
    keepRunningOnClose: true,
    extraArgs: [],
    network: true,
    runId: r.run_id,
    autostart: true,
    autoRestart: true,
  };
}

function loadSettings(): Settings {
  if (lab && role && role.role === "town") return labSettings(lab, role);
  const repo = REPO;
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

function createObserverWindow(): void {
  if (win) { win.show(); win.focus(); return; }
  win = new BrowserWindow({
    width: 1600, height: 980, minWidth: 1280, minHeight: 800, title: "MAS monitoring station",
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  const url = observer!.url;
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (e, to) => { if (!to.startsWith(url)) e.preventDefault(); });
  void win.loadURL(`data:text/html,${encodeURIComponent("<body style='font:16px system-ui;padding:40px'>Starting the monitoring station…</body>")}`);
  void observer!.start().then((ok) => {
    if (!win) return;
    if (ok) void win.loadURL(url);
    else dialog.showErrorBox("Monitoring station", `The monitoring service did not start.\n\n${observer!.logTail()}`);
  });
  win.on("close", (e) => { if (!quitting) { e.preventDefault(); win?.hide(); } });
  win.on("closed", () => { win = null; });
}

function createWindow(): void {
  if (mode === "observer") return createObserverWindow();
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
  if (DISPLAY) { // Esc leaves full screen, F11 toggles it
    win.webContents.on("before-input-event", (_e, input) => {
      if (input.type !== "keyDown" || !win) return;
      if (input.key === "Escape" && win.isFullScreen()) win.setFullScreen(false);
      if (input.key === "F11") win.setFullScreen(!win.isFullScreen());
    });
  }
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (e) => e.preventDefault());
  win.loadFile(join(__dirname, "../renderer/index.html"));
  win.on("close", async (e) => {
    if (quitting) return;
    e.preventDefault();
    if (mode === "setup") { quitting = true; app.quit(); return; }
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

async function importSetupDialog(): Promise<{ ok: boolean; message: string }> {
  if (!lab) return { ok: false, message: "not in lab mode" };
  const pick = await dialog.showOpenDialog({
    title: "Choose this PC's setup file",
    filters: [{ name: "MAS setup file", extensions: ["maslab"] }],
    properties: ["openFile"],
  });
  const file = pick.filePaths[0];
  if (pick.canceled || !file) return { ok: false, message: "" };
  if (mode === "town") await service.stopTown(); // a new setup starts this PC's town again
  observer?.stop();
  const r = await lab.importSetup(file);
  return r.code === 0 ? { ok: true, message: r.out } : { ok: false, message: r.out || `install failed (${r.code})` };
}

function relaunch(): void {
  quitting = true;
  app.relaunch();
  app.exit(0);
}

function createTray(): void {
  tray = new Tray(trayIcon());
  tray.setToolTip(mode === "observer" ? "MAS monitoring station" : "MAS town");
  const labItems: Electron.MenuItemConstructorOptions[] = lab ? [
    { type: "separator" },
    { label: "Open the data folder", click: () => void shell.openPath(lab.home) },
    { label: "Import a new setup file…", click: async () => {
      const r = await importSetupDialog();
      if (r.ok) relaunch(); else if (r.message) dialog.showErrorBox("Setup file", r.message);
    } },
    { label: "Set up this PC again…", click: async () => {
      const { response } = await dialog.showMessageBox({
        type: "warning",
        buttons: ["Cancel", "Set up again"],
        defaultId: 0,
        message: "Set up this PC again?",
        detail: "This PC stops its part of the lab and shows the setup screen. The old setup and data are kept in the data folder (renamed …-before-<date>).",
      });
      if (response !== 1) return;
      if (mode === "town") await service.stopTown();
      observer?.stop();
      lab.reset();
      relaunch();
    } },
  ] : [];
  const items: Electron.MenuItemConstructorOptions[] = mode === "observer" ? [
    { label: "Open", click: () => createWindow() },
    { label: "Quit (stops monitoring; towns keep their events)", click: () => { observer?.stop(); quitting = true; app.quit(); } },
  ] : [
    { label: "Open", click: () => createWindow() },
    { label: "Quit (town keeps running)", click: () => { quitting = true; app.quit(); } },
    { label: "Stop the town and quit", click: async () => { await service.stopTown(); quitting = true; app.quit(); } },
  ];
  tray.setContextMenu(Menu.buildFromTemplate([...items, ...labItems]));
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
  ipcMain.handle(CH.appInfo, () => ({ mode: mode === "setup" ? "setup" : "town", service: service.state, config: loadSettings().config, display: DISPLAY }));
  // setup screen (lab mode only)
  ipcMain.handle(CH.labInfo, () => ({ home: lab?.home ?? "", addresses: localAddresses(), setupDir: lab?.setupDir ?? "" }));
  ipcMain.handle(CH.labImport, () => importSetupDialog());
  ipcMain.handle(CH.labCreate, async (_e, raw: unknown) => {
    if (!lab || mode !== "setup") throw new Error("this PC is already set up");
    const { towns, observer: host } = LabCreateArgs.parse(raw);
    const r = await lab.create(towns, host);
    return { ok: r.code === 0, message: r.out, files: r.files, folder: lab.setupDir };
  });
  ipcMain.handle(CH.labOpenSetupFolder, () => { if (lab) void shell.openPath(lab.setupDir); });
  ipcMain.handle(CH.labRelaunch, () => relaunch());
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
    if (lab) {
      try {
        lab.seedHome();
        role = await lab.whoami();
      } catch (e) {
        dialog.showErrorBox("MAS lab", `This PC's setup could not be read:\n${(e as Error).message}\n\nUse the tray menu: Import a new setup file.`);
      }
      mode = role === null ? "setup" : role.role;
      if (role) {
        if (app.isPackaged) app.setLoginItemSettings({ openAtLogin: true }); // starts again after a reboot
        if (role.role === "town" && !flag("windowed")) DISPLAY = true; // the town PC's screen shows its town
        if (role.role === "observer") observer = new ObserverService(lab, role, (m) => console.log(`[observer] ${m}`));
      }
    }
    service = new TownService(loadSettings(), app.getPath("userData"));
    service.onChange((s) => win?.webContents.send(CH.serviceState, s));
    registerIpc();
    createTray();
    createWindow();
    if (DISPLAY || mode === "observer") powerSaveBlocker.start("prevent-display-sleep");
    if (mode !== "town") return; // setup screen, or the monitoring station (its own service)
    await service.ensure();
    setInterval(() => void service.poll(), 3000);
  });
  // closing every window does not quit: the tray keeps the app (and the town) alive
  app.on("window-all-closed", () => { if (quitting) app.quit(); });
  app.on("before-quit", () => { quitting = true; });
  app.on("will-quit", () => observer?.stop());
}
