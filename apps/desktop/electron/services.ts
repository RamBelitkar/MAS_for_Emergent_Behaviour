// Supervise the Python town service (README_ELECTRON_APP §6).
//
// The service is started detached with a fresh token, so closing the window or quitting the app
// does not stop the town. Its port and token are kept in the user data folder (mode 600); the next
// launch re-attaches if the service still answers. "Stop town" calls /control/stop and then ends it.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, isAbsolute, join } from "node:path";
import type { ServiceState } from "./ipc";

export type Settings = {
  python: string;
  pythonArgs?: string[]; // what runs the town service: default ["-m", "mas.town"]; packaged: ["town"] (mas-node)
  repo: string;
  config: string;
  db?: string;
  apiPort: number;
  keepRunningOnClose: boolean;
  extraArgs: string[];
  network?: boolean; // connect to peer towns (--network)
  runId?: string; // simulation id for a new run (lab runs share one)
  autostart?: boolean; // start the run as soon as the service is up
  autoRestart?: boolean; // restart a crashed service; it resumes from its last checkpoint
};

const RESTART_WINDOW_MS = 3_600_000;
const MAX_RESTARTS = 10;

type Session = { pid: number; port: number; token: string; config: string };

export class TownService {
  state: ServiceState;
  private session: Session | null = null;
  private listeners: ((s: ServiceState) => void)[] = [];
  private restarts: number[] = [];
  private restarting = false;

  constructor(private settings: Settings, private dataDir: string) {
    this.state = { state: "stopped", logTail: [], apiPort: settings.apiPort };
  }

  get sessionFile() { return join(this.dataDir, "service.json"); }
  get logFile() { return join(this.dataDir, "logs", "town-service.log"); }
  get port() { return this.session?.port ?? this.settings.apiPort; }
  get token() { return this.session?.token ?? ""; }

  onChange(fn: (s: ServiceState) => void) { this.listeners.push(fn); }

  private set(s: Partial<ServiceState>) {
    this.state = { ...this.state, ...s, apiPort: this.port };
    for (const fn of this.listeners) fn(this.state);
  }

  logTail(lines = 40): string[] {
    if (!existsSync(this.logFile)) return [];
    const text = readFileSync(this.logFile, "utf8");
    return text.split("\n").filter(Boolean).slice(-lines);
  }

  async request(path: string, init: RequestInit = {}): Promise<Response> {
    return fetch(`http://127.0.0.1:${this.port}${path}`, {
      ...init,
      headers: { ...(init.headers ?? {}), Authorization: `Bearer ${this.token}`, "Content-Type": "application/json" },
      signal: AbortSignal.timeout(10_000),
    });
  }

  private async alive(): Promise<boolean> {
    try { return (await this.request("/status")).ok; } catch { return false; }
  }

  /** Re-attach to a service started by an earlier launch, or start a new one. */
  async ensure(): Promise<void> {
    if (existsSync(this.sessionFile)) {
      try {
        this.session = JSON.parse(readFileSync(this.sessionFile, "utf8")) as Session;
        if (this.session.config === this.settings.config && (await this.alive())) {
          this.set({ state: "attached", message: `re-attached to the running town (pid ${this.session.pid})`, logTail: this.logTail() });
          return;
        }
      } catch { /* stale or broken file: start fresh */ }
      this.session = null;
      rmSync(this.sessionFile, { force: true });
    }
    await this.start();
  }

  async start(): Promise<void> {
    const token = randomBytes(32).toString("base64url");
    mkdirSync(dirname(this.logFile), { recursive: true });
    const out = openSync(this.logFile, "a");
    const args = [...(this.settings.pythonArgs ?? ["-m", "mas.town"]), "--config", this.settings.config, "--serve", "--api-port", String(this.settings.apiPort)];
    const db = this.settings.db;
    const dbPath = db ? (isAbsolute(db) ? db : join(this.settings.repo, db)) : undefined; // relative to the repo (cwd)
    const resume = dbPath !== undefined && existsSync(dbPath);
    if (db) args.push("--db", db);
    if (resume) args.push("--resume");
    if (this.settings.network) args.push("--network");
    if (this.settings.runId && !resume) args.push("--run-id", this.settings.runId);
    if (this.settings.autostart) args.push("--autostart");
    args.push(...this.settings.extraArgs);
    this.set({ state: "starting", message: `starting ${this.settings.python} ${args.join(" ")}` });
    const child = spawn(this.settings.python, args, {
      cwd: this.settings.repo,
      env: { ...process.env, MAS_LOCAL_TOKEN: token },
      detached: true, // the town outlives the window and the app
      windowsHide: true, // no console window on Windows
      stdio: ["ignore", out, out],
    });
    closeSync(out);
    child.unref();
    this.session = { pid: child.pid ?? -1, port: this.settings.apiPort, token, config: this.settings.config };
    mkdirSync(this.dataDir, { recursive: true });
    writeFileSync(this.sessionFile, JSON.stringify(this.session), { mode: 0o600 });
    let exited: number | null = null;
    child.on("exit", (code) => { exited = code ?? -1; });
    const deadline = Date.now() + 30_000;
    while (Date.now() < deadline) {
      if (exited !== null) break;
      if (await this.alive()) { this.set({ state: "ready", message: undefined, logTail: this.logTail() }); return; }
      await new Promise((r) => setTimeout(r, 300));
    }
    this.set({
      state: "error",
      message: exited !== null ? `the town service exited (code ${exited})` : "the town service did not answer within 30 s",
      logTail: this.logTail(),
    });
  }

  private processAlive(): boolean {
    if (!this.session || this.session.pid <= 0) return false;
    try { process.kill(this.session.pid, 0); return true; } catch { return false; }
  }

  /** Watch the service. A crashed service is restarted (it resumes from its last checkpoint and
   *  catches up with the other towns); a service that is alive but slow only shows the banner. */
  async poll(): Promise<void> {
    if (this.state.state === "starting" || this.session === null || this.restarting) return;
    const ok = await this.alive();
    if (ok) {
      if (this.state.state === "error") this.set({ state: "ready", message: undefined });
      return;
    }
    if (this.settings.autoRestart !== false && !this.processAlive()) {
      const now = Date.now();
      this.restarts = this.restarts.filter((t) => now - t < RESTART_WINDOW_MS);
      if (this.restarts.length < MAX_RESTARTS) {
        this.restarts.push(now);
        this.restarting = true;
        this.set({ state: "error", message: "the town service stopped; restarting it (it resumes where it left off)", logTail: this.logTail(), restarts: this.restarts.length });
        rmSync(this.sessionFile, { force: true });
        this.session = null;
        try { await this.start(); } finally { this.restarting = false; }
        this.set({ restarts: this.restarts.length });
        return;
      }
      this.set({ state: "error", message: `the town service crashed ${MAX_RESTARTS} times in an hour; not restarting it again`, logTail: this.logTail() });
      return;
    }
    if (this.state.state !== "error") this.set({ state: "error", message: "the town service stopped answering", logTail: this.logTail() });
  }

  async stopTown(): Promise<void> {
    if (this.session === null) return;
    try { await this.request("/control/stop", { method: "POST", body: JSON.stringify({ reason: "desktop app: stop town" }) }); } catch { /* already gone */ }
    try { process.kill(this.session.pid, "SIGTERM"); } catch { /* already gone */ }
    rmSync(this.sessionFile, { force: true });
    this.session = null;
    this.set({ state: "stopped", message: "town stopped" });
  }
}
