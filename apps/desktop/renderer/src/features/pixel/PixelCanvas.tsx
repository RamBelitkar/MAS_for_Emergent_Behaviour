// React wrapper around the framework-free pixel renderer.
import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import { PixelTown } from "../../pixel/renderer";
import type { Scene } from "../../pixel/scene";

export type PixelHandle = PixelTown | null;

export const PixelCanvas = forwardRef<PixelHandle, {
  scene: Scene | null; selected: string | null; onSelect(id: string | null): void; names: Record<string, string>; minimap?: boolean;
}>(function PixelCanvas({ scene, selected, onSelect, names, minimap = true }, ref) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const mini = useRef<HTMLCanvasElement>(null);
  const town = useRef<PixelTown | null>(null);
  const select = useRef(onSelect);
  select.current = onSelect;
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);

  // created in a layout effect so the imperative handle below sees it
  useLayoutEffect(() => {
    const t = new PixelTown(canvas.current!, {
      onSelect: (id) => select.current(id),
      onHover: (id, x, y) => setHover(id ? { id, x, y } : null),
    });
    t.attachMinimap(minimap ? mini.current : null);
    town.current = t;
    return () => { t.destroy(); town.current = null; };
  }, [minimap]);
  useImperativeHandle<PixelHandle, PixelHandle>(ref, () => town.current, [minimap]);
  useEffect(() => { if (scene) town.current?.setScene(scene); }, [scene, minimap]);
  useEffect(() => { town.current?.select(selected); }, [selected]);

  return (
    <div className="px-stage">
      <canvas ref={canvas} className="px-canvas" role="img" aria-label="Pixel town map: drag to pan, scroll to zoom, click an agent to select" />
      {hover && <span className="sr-only" aria-live="polite">{names[hover.id] ?? hover.id}</span>}
      <div className="px-zoom">
        <button className="px-btn" onClick={() => town.current?.zoom(1.25)} aria-label="Zoom in">+</button>
        <button className="px-btn" onClick={() => town.current?.zoom(0.8)} aria-label="Zoom out">−</button>
        <button className="px-btn" onClick={() => town.current?.fit()} aria-label="Show whole town">⤢</button>
      </div>
      {minimap && (
        <div className="px-mini px-frame">
          <div className="px-title">Town map</div>
          <canvas ref={mini} aria-label="Minimap: click to move the view" />
        </div>
      )}
    </div>
  );
});
