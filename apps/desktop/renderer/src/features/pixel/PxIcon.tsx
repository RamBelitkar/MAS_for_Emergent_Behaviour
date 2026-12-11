// A pixel icon as a tiny canvas (decorative: the text next to it carries the meaning).
import { useEffect, useRef } from "react";
import type { Icon } from "../../pixel/scene";
import { drawIcon, drawPortrait } from "../../pixel/sprites";

export function PxIcon({ icon, size = 2 }: { icon: Icon; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current?.getContext("2d");
    if (!c) return;
    c.clearRect(0, 0, 7 * size, 7 * size);
    drawIcon(c, icon, 0, 0, size);
  }, [icon, size]);
  return <canvas ref={ref} width={7 * size} height={7 * size} className="px-icon" aria-hidden />;
}

export function Portrait({ id, role, down, size = 96 }: { id: string; role: string; down?: boolean; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (ref.current) drawPortrait(ref.current, id, role, down);
  }, [id, role, down]);
  return <canvas ref={ref} width={size} height={size} className="px-portrait" aria-hidden />;
}
