// IPC channel definitions and payload validation (README_ELECTRON_APP §3, §5).
// The renderer can only read the API paths listed here and send the four run commands.
import { z } from "zod";

export const CH = {
  apiGet: "mas:api:get",
  control: "mas:control",
  streamInfo: "mas:stream:info",
  appInfo: "mas:app:info",
  appRestart: "mas:app:restart-service",
  appQuit: "mas:app:quit",
  serviceState: "mas:service:state",
  labInfo: "mas:lab:info",
  labImport: "mas:lab:import",
  labCreate: "mas:lab:create",
  labOpenSetupFolder: "mas:lab:open-setup-folder",
  labRelaunch: "mas:lab:relaunch",
} as const;

// GET paths the renderer may read: /status, /agents, /agents/<id>, /world, /metrics/local, /events?...
const AGENT_ID = /^agent-[a-z0-9]+(?:-[a-z0-9]+)*-\d{3,}$/;
export const ApiPath = z.string().max(300).refine((p) => {
  const [path, query] = p.split("?", 2);
  if (path === "/events") return query === undefined || /^[a-z_=0-9.,&]*$/.test(query);
  if (path?.startsWith("/agents/")) return AGENT_ID.test(path.slice(8)) && query === undefined;
  return ["/status", "/agents", "/world", "/metrics/local", "/metrics/interactions", "/health"].includes(path ?? "") && query === undefined;
}, "path not allowed");

export const ControlArgs = z.object({
  action: z.enum(["start", "pause", "resume", "stop"]),
  reason: z.string().max(200).optional(),
});

// setup screen: the monitoring PC types the towns' addresses once
const HOST = z.string().min(1).max(253).regex(/^[A-Za-z0-9.-]+(?::\d{1,5})?$/, "use an IP address or host name");
export const LabCreateArgs = z.object({
  towns: z.array(z.object({ id: z.enum(["town-a", "town-b", "town-c"]), host: HOST })).min(1).max(3),
  observer: HOST,
});

export const QuitArgs = z.object({ stopTown: z.boolean() });

export type ServiceState = {
  state: "starting" | "ready" | "attached" | "error" | "stopped";
  message?: string;
  logTail: string[];
  apiPort: number;
  restarts?: number; // automatic restarts of a crashed town service (it resumes from its checkpoint)
};
