// Lab mode of the packaged app (README_INSTALLATION). One installer for every PC; a PC becomes a
// town or the monitoring station by importing its setup file (or by creating the lab).
//
// Everything the PC writes lives in its data folder (`home`): configs/, keys/, data/, logs/,
// prototype/configs/ — the same layout as the repository, so the Python side runs unchanged.
// The Python side is `mas-node` (packaging/mas_node.py), frozen with PyInstaller and shipped
// in the app's resources; no Python install is needed on the lab PCs.
import { execFile, spawn, type ChildProcess } from "node:child_process";
import { closeSync, cpSync, existsSync, mkdirSync, openSync, readdirSync, readFileSync, renameSync, rmSync } from "node:fs";
import { networkInterfaces } from "node:os";
import { join } from "node:path";

export type Role = {
  role: "town" | "observer";
  id: string;
  run_id: string;
  config: string;
  db?: string;
  towns: { town_id: string; host: string; port: number }[];
  observer?: { host: string; port: number };
};

export type RunResult = { code: number; out: string };

export class Lab {
  constructor(
    readonly home: string, // writable data folder of this PC
    readonly node: string[], // command that runs mas-node: [exe] or [python, mas_node.py]
    readonly seed: string, // read-only defaults: configs/ and prototype/configs/
  ) {}

  get setupDir() { return join(this.home, "setup-files"); }
  get logDir() { return join(this.home, "logs"); }

  /** First start: copy the default configs into the data folder (never overwrites). */
  seedHome(): void {
    mkdirSync(this.home, { recursive: true });
    const pairs: [string, string][] = [
      [join(this.seed, "configs"), join(this.home, "configs")],
      [join(this.seed, "prototype", "configs"), join(this.home, "prototype", "configs")],
    ];
    for (const [src, dest] of pairs) {
      if (!existsSync(src)) continue;
      cpSync(src, dest, {
        recursive: true,
        force: false,
        errorOnExist: false,
        filter: (p) => !p.includes(`${join("configs", "lab")}`) && !p.endsWith("lab-observer.yaml"),
      });
    }
  }

  run(args: string[], timeoutMs = 60_000): Promise<RunResult> {
    const [cmd, ...pre] = this.node;
    return new Promise((resolve) => {
      execFile(cmd!, [...pre, "lab", "--repo", this.home, ...args], { cwd: this.home, timeout: timeoutMs, windowsHide: true },
        (err, stdout, stderr) => {
          const code = err ? (typeof err.code === "number" ? err.code : 1) : 0;
          resolve({ code, out: `${stdout}${stderr}`.trim() });
        });
    });
  }

  /** This PC's role, or null when the PC is not set up yet. */
  async whoami(): Promise<Role | null> {
    if (!existsSync(join(this.home, "configs", "lab", "lab.yaml"))) return null;
    const r = await this.run(["whoami"]);
    if (r.code !== 0) throw new Error(r.out || "mas-node lab whoami failed");
    return JSON.parse(r.out.split("\n").pop() ?? "") as Role;
  }

  async importSetup(file: string): Promise<RunResult> {
    return this.run(["install", file, "--force"]);
  }

  /** Forget this PC's role (new addresses, a new run): the old setup and databases are kept aside. */
  reset(): void {
    const stamp = new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
    const move = (rel: string) => {
      const from = join(this.home, rel);
      if (existsSync(from)) renameSync(from, join(this.home, `${rel}-before-${stamp}`));
    };
    move(join("configs", "lab"));
    move(join("data", "lab"));
    rmSync(join(this.home, "prototype", "configs", "lab-observer.yaml"), { force: true });
  }

  /** Monitoring PC: write the lab and one setup file per PC into setup-files/. */
  async create(towns: { id: string; host: string }[], observerHost: string): Promise<RunResult & { files: string[] }> {
    rmSync(this.setupDir, { recursive: true, force: true });
    const args = ["init", "--observer", observerHost, "--pack", this.setupDir];
    for (const t of towns) args.push("--town", `${t.id}=${t.host}`);
    const r = await this.run(args);
    if (r.code !== 0) return { ...r, files: [] };
    // keep only this PC's private key: the towns' keys travel in their setup files
    for (const t of towns) rmSync(join(this.home, "keys", `${t.id}.ed25519`), { force: true });
    rmSync(join(this.home, "keys", "lab-bundles"), { recursive: true, force: true });
    rmSync(join(this.setupDir, "observer.maslab"), { force: true }); // this PC is the monitoring PC already
    const files = readdirSync(this.setupDir).filter((f) => f.endsWith(".maslab")).map((f) => join(this.setupDir, f));
    return { ...r, files };
  }
}

/** IPv4 addresses of this PC (for the setup form). */
export function localAddresses(): string[] {
  const out: string[] = [];
  for (const list of Object.values(networkInterfaces()))
    for (const a of list ?? []) if (a.family === "IPv4" && !a.internal) out.push(a.address);
  return out;
}

/** The monitoring station's observer service: started with the app, restarted if it crashes.
 *  Towns keep their events while it is down and resend them when it is back (async link). */
export class ObserverService {
  private child: ChildProcess | null = null;
  private stopping = false;
  private crashes: number[] = [];
  readonly apiPort = 8302;

  constructor(private lab: Lab, private role: Role, private onState: (msg: string) => void) {}

  get url() { return `http://127.0.0.1:${this.apiPort}/`; }
  get logFile() { return join(this.lab.logDir, "observer.log"); }

  async alive(): Promise<boolean> {
    try { return (await fetch(`${this.url}api/runs`, { signal: AbortSignal.timeout(3000) })).ok; } catch { return false; }
  }

  logTail(lines = 20): string {
    return existsSync(this.logFile) ? readFileSync(this.logFile, "utf8").split("\n").filter(Boolean).slice(-lines).join("\n") : "";
  }

  async start(): Promise<boolean> {
    if (await this.alive()) return true;
    mkdirSync(this.lab.logDir, { recursive: true });
    const out = openSync(this.logFile, "a");
    const [cmd, ...pre] = this.lab.node;
    this.child = spawn(cmd!, [...pre, "observer", "--config", this.role.config, "--api-port", String(this.apiPort)], {
      cwd: join(this.lab.home, "prototype"),
      stdio: ["ignore", out, out],
      windowsHide: true,
    });
    closeSync(out);
    this.child.on("exit", (code) => {
      this.child = null;
      if (this.stopping) return;
      const now = Date.now();
      this.crashes = this.crashes.filter((t) => now - t < 3_600_000);
      this.crashes.push(now);
      if (this.crashes.length > 10) { this.onState(`the monitoring service crashed 10 times in an hour (see ${this.logFile})`); return; }
      this.onState(`the monitoring service stopped (code ${code}); restarting it`);
      setTimeout(() => void this.start(), 3000);
    });
    for (let i = 0; i < 120; i++) {
      if (await this.alive()) { this.onState("ready"); return true; }
      if (this.child === null) break;
      await new Promise((r) => setTimeout(r, 250));
    }
    return false;
  }

  stop(): void {
    this.stopping = true;
    this.child?.kill();
    this.child = null;
  }
}
