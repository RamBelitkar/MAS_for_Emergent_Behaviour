// Shape of `window.mas`, shared by preload (implementation) and renderer (use).
export type ServiceState = {
  state: "starting" | "ready" | "attached" | "error" | "stopped";
  message?: string;
  logTail: string[];
  apiPort: number;
  restarts?: number; // automatic restarts of a crashed town service (it resumes from its checkpoint)
};

export type RunCommand = "start" | "pause" | "resume" | "stop";

export interface MasBridge {
  api: { get(path: string): Promise<unknown> };
  control(action: RunCommand, reason?: string): Promise<unknown>;
  stream: { info(): Promise<{ url: string }> };
  app: {
    info(): Promise<{ mode: "town" | "setup"; service: ServiceState; config: string; display: boolean }>;
    restartService(): Promise<ServiceState>;
    quit(stopTown: boolean): Promise<void>;
    onServiceState(fn: (s: ServiceState) => void): () => void;
  };
  /** Setup screen of the installed app (README_INSTALLATION §4-5). */
  lab: {
    info(): Promise<{ home: string; addresses: string[]; setupDir: string }>;
    importSetup(): Promise<{ ok: boolean; message: string }>;
    create(args: { towns: { id: LabTownId; host: string }[]; observer: string }): Promise<{ ok: boolean; message: string; files: string[]; folder: string }>;
    openSetupFolder(): Promise<void>;
    relaunch(): Promise<void>;
  };
}

export type LabTownId = "town-a" | "town-b" | "town-c";

declare global {
  interface Window {
    mas: MasBridge;
  }
}
