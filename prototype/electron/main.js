// Observer station shell (README_ELECTRON_APP §9, observer mode). Starts the observer service
// (python -m observer) unless one already answers on the API port, then shows its dashboard.
// The service keeps ingesting while the window is closed only if it was started separately;
// a service this shell started is stopped with it, after the window closes.
const { app, BrowserWindow, dialog } = require("electron");
const { spawn } = require("node:child_process");
const { existsSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");         // prototype/
const REPO = path.resolve(ROOT, "..");
const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : dflt;
};
const API_PORT = Number(arg("api-port", "8302"));
const URL = `http://127.0.0.1:${API_PORT}/`;
let service = null;

const ping = () => new Promise((res) => {
  http.get(`${URL}api/runs`, (r) => { r.resume(); res(r.statusCode === 200); }).on("error", () => res(false));
});

async function ensureService() {
  if (await ping()) return;
  const venv = path.join(REPO, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const python = arg("python", existsSync(venv) ? venv : "python3");
  const args = ["-m", "observer", "--config", arg("config", "configs/observer.yaml"), "--api-port", String(API_PORT)];
  if (arg("listen-port")) args.push("--listen-port", arg("listen-port"));
  if (arg("db")) args.push("--db", arg("db"));
  service = spawn(python, args, { cwd: ROOT, stdio: "inherit", env: { ...process.env, PYTHONPATH: REPO } });
  service.on("exit", (code) => { service = null; if (code) console.error(`observer exited with ${code}`); });
  for (let i = 0; i < 60; i++) {
    if (await ping()) return;
    if (!service) throw new Error("the observer service exited during start-up (see the terminal)");
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`the observer did not answer on ${URL}`);
}

async function createWindow() {
  const win = new BrowserWindow({
    width: 1600, height: 980, title: "MAS observer station", backgroundColor: "#2b1d16",
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
  });
  win.setMenuBarVisibility(false);
  // only the local dashboard; links elsewhere are refused
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (e, url) => { if (!url.startsWith(URL)) e.preventDefault(); });
  try {
    await ensureService();
    await win.loadURL(URL);
  } catch (e) {
    dialog.showErrorBox("Observer station", `${e.message}\n\nCheck keys/observer.ed25519 and prototype/configs/observer.yaml (prototype/README.md).`);
    app.quit();
  }
}

function stopService() {
  if (service) { service.kill("SIGTERM"); service = null; }
}

app.whenReady().then(createWindow);
app.on("window-all-closed", () => app.quit());
app.on("will-quit", stopService);
// a signal to the shell (Ctrl-C, kill) must not leave the observer it started behind
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => { stopService(); app.quit(); });
