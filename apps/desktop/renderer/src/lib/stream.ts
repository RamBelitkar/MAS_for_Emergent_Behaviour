// Live connection to WS /stream with reconnect and exponential backoff (README_ELECTRON_APP §5).
import type { StreamMessage } from "../generated";

export type StreamState = "connecting" | "open" | "closed";

export function openStream(onMessage: (m: StreamMessage) => void, onState: (s: StreamState) => void): () => void {
  let ws: WebSocket | null = null;
  let delay = 500;
  let stopped = false;
  let timer: number | undefined;

  const connect = async () => {
    if (stopped) return;
    onState("connecting");
    let url: string;
    try {
      url = (await window.mas.stream.info()).url;
    } catch {
      retry();
      return;
    }
    ws = new WebSocket(url);
    ws.onopen = () => { delay = 500; onState("open"); };
    ws.onmessage = (e) => {
      try { onMessage(JSON.parse(String(e.data)) as StreamMessage); } catch { /* ignore malformed frames */ }
    };
    ws.onclose = () => { onState("closed"); retry(); };
  };
  const retry = () => {
    if (stopped) return;
    timer = window.setTimeout(connect, delay);
    delay = Math.min(delay * 2, 10_000);
  };
  void connect();
  return () => { stopped = true; window.clearTimeout(timer); ws?.close(); };
}
