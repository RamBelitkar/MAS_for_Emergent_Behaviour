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
    info(): Promise<{ mode: "town"; service: ServiceState; config: string; display: boolean }>;
    restartService(): Promise<ServiceState>;
    quit(stopTown: boolean): Promise<void>;
    onServiceState(fn: (s: ServiceState) => void): () => void;
  };
}

declare global {
  interface Window {
    mas: MasBridge;
  }
}
