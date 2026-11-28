import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { autoLength, bbox, tapeOf, useEditor } from "../lib/store";
import type { Element, LabelDocument, Preview } from "../lib/types";

type Handle = "n" | "s" | "e" | "w" | "ne" | "nw" | "se" | "sw" | "p1" | "p2";
interface Guide { axis: "x" | "y"; at: number }

interface Gesture {
  kind: "move" | "resize" | "marquee";
  handle?: Handle;
  startX: number;
  startY: number;
  origin: Record<string, Element>;
  ids: string[];
  moved: boolean;
}

const HANDLES: Handle[] = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];
const MIN = 0.8;

export default function Canvas({ preview, busy }: { preview: Preview | null; busy: boolean }) {
  const { doc, selection, zoom, showGrid, snap } = useEditor();
  const select = useEditor((s) => s.select);
  const begin = useEditor((s) => s.begin);
  const live = useEditor((s) => s.live);
  const setZoom = useEditor((s) => s.setZoom);
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [fit, setFit] = useState(8);
  const [guides, setGuides] = useState<Guide[]>([]);
  const [marquee, setMarquee] = useState<null | { x: number; y: number; w: number; h: number }>(null);
  const gesture = useRef<Gesture | null>(null);

  const tape = tapeOf(doc.tape);
  const tapeH = tape?.physical_mm ?? 12;
  const len = autoLength(doc);
  const z = zoom ?? fit;

  // ------------------------------------------------------------------ fit to container
  useLayoutEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      const w = el.clientWidth - 64;
      const h = el.clientHeight - 90;
      setFit(Math.max(2, Math.min(40, w / len, h / tapeH)));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [len, tapeH]);

  // pinch / ctrl+wheel zoom
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const cur = useEditor.getState().zoom ?? fit;
      setZoom(Math.max(1.5, Math.min(60, cur * Math.exp(-e.deltaY * 0.01))));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [fit, setZoom]);

  const toMm = useCallback((clientX: number, clientY: number) => {
    const r = svgRef.current!.getBoundingClientRect();
    return { x: (clientX - r.left) / z, y: (clientY - r.top) / z };
  }, [z]);

  // ------------------------------------------------------------------ snapping
  const snapTargets = useCallback((d: LabelDocument, exclude: string[]) => {
    const xs = [d.margin_mm, len / 2, len - d.margin_mm];
    const ys = [tapeH / 2];
    if (tape) ys.push(tape.offset_mm, tape.offset_mm + tape.print_mm);
    for (const e of d.elements) {
      if (exclude.includes(e.id) || e.hidden) continue;
      const b = bbox(e);
      xs.push(b.x, b.x + b.w / 2, b.x + b.w);
      ys.push(b.y, b.y + b.h / 2, b.y + b.h);
    }
    return { xs, ys };
  }, [len, tape, tapeH]);

  function snapDelta(values: number[], targets: number[], thr: number): [number, number | null] {
    let best = thr, delta = 0, at: number | null = null;
    for (const v of values) for (const t of targets) {
      const dd = t - v;
      if (Math.abs(dd) < best) { best = Math.abs(dd); delta = dd; at = t; }
    }
    return [delta, at];
  }

  // ------------------------------------------------------------------ pointer handling
  const onElementDown = (e: React.PointerEvent, el: Element, handle?: Handle) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
    let ids = selection;
    if (!handle) {
      if (e.shiftKey || e.metaKey) {
        ids = selection.includes(el.id) ? selection.filter((i) => i !== el.id) : [...selection, el.id];
        select(ids);
        if (!ids.includes(el.id)) return;
      } else if (!selection.includes(el.id)) {
        ids = [el.id];
        select(ids);
      }
    }
    const movable = (handle ? [el.id] : ids).filter((id) => !doc.elements.find((x) => x.id === id)?.locked);
    if (!movable.length) return;
    const origin: Record<string, Element> = {};
    for (const x of doc.elements) if (movable.includes(x.id)) origin[x.id] = x;
    gesture.current = { kind: handle ? "resize" : "move", handle, startX: e.clientX, startY: e.clientY, origin,
                        ids: movable, moved: false };
  };

  const onBackgroundDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
    if (!e.shiftKey) select([]);
    gesture.current = { kind: "marquee", startX: e.clientX, startY: e.clientY, origin: {}, ids: [], moved: false };
  };

  const onMove = (e: React.PointerEvent) => {
    const g = gesture.current;
    if (!g) return;
    const dx = (e.clientX - g.startX) / z;
    const dy = (e.clientY - g.startY) / z;
    if (!g.moved && Math.hypot(e.clientX - g.startX, e.clientY - g.startY) < 3) return;
    if (!g.moved && g.kind !== "marquee") begin();
    g.moved = true;
    const thr = 6 / z;
    const useSnap = snap && !e.altKey;

    if (g.kind === "marquee") {
      const a = toMm(g.startX, g.startY), b = toMm(e.clientX, e.clientY);
      setMarquee({ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) });
      return;
    }

    if (g.kind === "move") {
      // snap the union box of the moved elements
      const boxes = g.ids.map((id) => bbox(g.origin[id]));
      const ux = Math.min(...boxes.map((b) => b.x)) + dx, uy = Math.min(...boxes.map((b) => b.y)) + dy;
      const ur = Math.max(...boxes.map((b) => b.x + b.w)) + dx, ub = Math.max(...boxes.map((b) => b.y + b.h)) + dy;
      let sx = 0, sy = 0;
      const gl: Guide[] = [];
      if (useSnap) {
        const t = snapTargets(doc, g.ids);
        const [ddx, ax] = snapDelta([ux, (ux + ur) / 2, ur], t.xs, thr);
        const [ddy, ay] = snapDelta([uy, (uy + ub) / 2, ub], t.ys, thr);
        sx = ddx; sy = ddy;
        if (ax !== null) gl.push({ axis: "x", at: ax });
        if (ay !== null) gl.push({ axis: "y", at: ay });
        if (ax === null && showGrid) sx = Math.round(ux * 2) / 2 - ux;
        if (ay === null && showGrid) sy = Math.round(uy * 2) / 2 - uy;
      }
      setGuides(gl);
      const mx = dx + sx, my = dy + sy;
      live((d) => ({
        ...d,
        elements: d.elements.map((el) => {
          const o = g.origin[el.id];
          if (!o) return el;
          if (o.type === "line") return { ...o, x: o.x + mx, y: o.y + my, x2: o.x2 + mx, y2: o.y2 + my };
          return { ...o, x: o.x + mx, y: o.y + my };
        }),
      }));
      return;
    }

    // resize
    const id = g.ids[0];
    const o = g.origin[id];
    const h = g.handle!;
    const t = useSnap ? snapTargets(doc, [id]) : null;
    const snapV = (v: number, axis: "x" | "y", gl: Guide[]) => {
      if (!t) return v;
      const [dd, at] = snapDelta([v], axis === "x" ? t.xs : t.ys, thr);
      if (at !== null) { gl.push({ axis, at }); return v + dd; }
      return showGrid ? Math.round(v * 2) / 2 : v;
    };
    const gl: Guide[] = [];
    if (o.type === "line") {
      let p = h === "p1" ? { x: o.x + dx, y: o.y + dy } : { x: o.x2 + dx, y: o.y2 + dy };
      p = { x: snapV(p.x, "x", gl), y: snapV(p.y, "y", gl) };
      if (e.shiftKey) {               // constrain to horizontal / vertical
        const ox = h === "p1" ? o.x2 : o.x, oy = h === "p1" ? o.y2 : o.y;
        if (Math.abs(p.x - ox) > Math.abs(p.y - oy)) p.y = oy; else p.x = ox;
      }
      setGuides(gl);
      live((d) => ({ ...d, elements: d.elements.map((el) => el.id !== id ? el
        : h === "p1" ? { ...o, x: p.x, y: p.y } : { ...o, x2: p.x, y2: p.y }) }));
      return;
    }
    let { x, y, w, h: hh } = o;
    const keepRatio = e.shiftKey || o.type === "qr" || o.type === "icon";
    if (h.includes("e")) w = snapV(o.x + o.w + dx, "x", gl) - x;
    if (h.includes("w")) { const nx = snapV(o.x + dx, "x", gl); w = o.x + o.w - nx; x = nx; }
    if (h.includes("s")) hh = snapV(o.y + o.h + dy, "y", gl) - y;
    if (h.includes("n")) { const ny = snapV(o.y + dy, "y", gl); hh = o.y + o.h - ny; y = ny; }
    if (keepRatio && h.length === 2) {
      const r = o.w / o.h;
      if (w / hh > r) w = hh * r; else hh = w / r;
      if (h.includes("w")) x = o.x + o.w - w;
      if (h.includes("n")) y = o.y + o.h - hh;
    }
    if (w < MIN) { if (h.includes("w")) x -= MIN - w; w = MIN; }
    if (hh < MIN) { if (h.includes("n")) y -= MIN - hh; hh = MIN; }
    setGuides(gl);
    live((d) => ({ ...d, elements: d.elements.map((el) => (el.id === id ? { ...o, x, y, w, h: hh } : el)) }));
  };

  const onUp = () => {
    const g = gesture.current;
    gesture.current = null;
    setGuides([]);
    if (g?.kind === "marquee" && marquee) {
      const hit = doc.elements.filter((el) => {
        const b = bbox(el);
        return !el.hidden && b.x < marquee.x + marquee.w && b.x + b.w > marquee.x && b.y < marquee.y + marquee.h && b.y + b.h > marquee.y;
      }).map((el) => el.id);
      select(hit);
    }
    setMarquee(null);
  };

  // ------------------------------------------------------------------ render
  const W = len * z, H = tapeH * z;
  const top = tape?.offset_mm ?? 0, band = tape?.print_mm ?? tapeH;
  const imgLen = preview?.total_length_mm ?? len;
  const selected = doc.elements.filter((e) => selection.includes(e.id));
  const hs = 9 / z; // handle size in mm

  return (
    <div className="canvas-wrap" ref={wrapRef} onPointerDown={(e) => { if (e.target === wrapRef.current) select([]); }}>
      <div className="canvas-stage" style={{ width: W + 48, height: H + 70 }}>
        <Ruler len={len} z={z} />
        <div className="tape" style={{ width: W, height: H, background: preview?.tape_color ?? "#fff" }}>
          {preview && (
            <img className="tape-preview" src={preview.image} alt="" draggable={false}
                 style={{ width: imgLen * z, height: H, opacity: busy ? 0.85 : 1 }} />
          )}
          <svg ref={svgRef} className="overlay" width={W} height={H} viewBox={`0 0 ${len} ${tapeH}`}
               onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
            <defs>
              <pattern id="hatch" width={1.2} height={1.2} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="1.2" stroke="currentColor" strokeWidth={0.25} />
              </pattern>
            </defs>
            <rect x={0} y={0} width={len} height={tapeH} fill="transparent" onPointerDown={onBackgroundDown} />
            {/* non-printable zones */}
            <g className="zone" pointerEvents="none">
              <rect x={0} y={0} width={len} height={top} fill="url(#hatch)" />
              <rect x={0} y={top + band} width={len} height={Math.max(0, tapeH - top - band)} fill="url(#hatch)" />
              <rect x={0} y={top} width={doc.margin_mm} height={band} fill="url(#hatch)" opacity={0.6} />
              <rect x={len - doc.margin_mm} y={top} width={doc.margin_mm} height={band} fill="url(#hatch)" opacity={0.6} />
            </g>
            {showGrid && <Grid len={len} h={tapeH} />}
            {doc.elements.map((el) => el.hidden ? null : (
              <HitBox key={el.id} el={el} z={z} selected={selection.includes(el.id)}
                      onDown={(e) => onElementDown(e, el)}
                      onDouble={() => window.dispatchEvent(new CustomEvent("ls:edit-text", { detail: el.id }))} />
            ))}
            {selected.map((el) => (
              <Selection key={el.id} el={el} hs={hs} z={z} single={selected.length === 1}
                         onHandle={(e, h) => onElementDown(e, el, h)} />
            ))}
            {guides.map((g, i) => g.axis === "x"
              ? <line key={i} className="guide" x1={g.at} x2={g.at} y1={-2} y2={tapeH + 2} />
              : <line key={i} className="guide" y1={g.at} y2={g.at} x1={-2} x2={len + 2} />)}
            {marquee && <rect className="marquee" x={marquee.x} y={marquee.y} width={marquee.w} height={marquee.h} />}
          </svg>
        </div>
        <div className="tape-caption" style={{ width: W }}>
          <span>{tape?.label ?? doc.tape}</span>
          <span>{len.toFixed(1)} mm {doc.length_mm ? "fest" : "auto"}</span>
        </div>
      </div>
    </div>
  );
}

function HitBox({ el, z, selected, onDown, onDouble }: {
  el: Element; z: number; selected: boolean; onDown: (e: React.PointerEvent) => void; onDouble: () => void;
}) {
  if (el.type === "line") {
    return (
      <g className={`hit ${selected ? "is-selected" : ""}`} onPointerDown={onDown} onDoubleClick={onDouble}>
        <line x1={el.x} y1={el.y} x2={el.x2} y2={el.y2} stroke="transparent" strokeWidth={Math.max(el.stroke_mm, 10 / z)} />
        <line className="hit-outline" x1={el.x} y1={el.y} x2={el.x2} y2={el.y2} />
      </g>
    );
  }
  const cx = el.x + el.w / 2, cy = el.y + el.h / 2;
  return (
    <g className={`hit ${selected ? "is-selected" : ""} ${el.locked ? "is-locked" : ""}`}
       transform={el.rotation ? `rotate(${el.rotation} ${cx} ${cy})` : undefined}
       onPointerDown={onDown} onDoubleClick={onDouble}>
      <rect x={el.x} y={el.y} width={el.w} height={el.h} fill="transparent" />
      <rect className="hit-outline" x={el.x} y={el.y} width={el.w} height={el.h} />
    </g>
  );
}

function Selection({ el, hs, z, single, onHandle }: {
  el: Element; hs: number; z: number; single: boolean; onHandle: (e: React.PointerEvent, h: Handle) => void;
}) {
  if (el.type === "line") {
    return (
      <g className="selection">
        {single && !el.locked && (["p1", "p2"] as Handle[]).map((h) => (
          <circle key={h} className="handle" cx={h === "p1" ? el.x : el.x2} cy={h === "p1" ? el.y : el.y2} r={hs / 2}
                  onPointerDown={(e) => onHandle(e, h)} />
        ))}
      </g>
    );
  }
  const cx = el.x + el.w / 2, cy = el.y + el.h / 2;
  const pos: Record<string, [number, number]> = {
    nw: [el.x, el.y], n: [cx, el.y], ne: [el.x + el.w, el.y], e: [el.x + el.w, cy],
    se: [el.x + el.w, el.y + el.h], s: [cx, el.y + el.h], sw: [el.x, el.y + el.h], w: [el.x, cy],
  };
  const small = el.w * z < 40 || el.h * z < 28;
  return (
    <g className="selection" transform={el.rotation ? `rotate(${el.rotation} ${cx} ${cy})` : undefined}>
      <rect className="sel-box" x={el.x} y={el.y} width={el.w} height={el.h} />
      {single && !el.locked && HANDLES.filter((h) => !small || h.length === 2).map((h) => (
        <rect key={h} className={`handle h-${h}`} x={pos[h][0] - hs / 2} y={pos[h][1] - hs / 2} width={hs} height={hs}
              rx={hs / 4} onPointerDown={(e) => onHandle(e, h)} />
      ))}
    </g>
  );
}

function Grid({ len, h }: { len: number; h: number }) {
  const lines = [];
  for (let x = 0; x <= len; x += 1) lines.push(<line key={`x${x}`} x1={x} x2={x} y1={0} y2={h} className={x % 5 ? "grid" : "grid major"} />);
  for (let y = 0; y <= h; y += 1) lines.push(<line key={`y${y}`} y1={y} y2={y} x1={0} x2={len} className={y % 5 ? "grid" : "grid major"} />);
  return <g pointerEvents="none">{lines}</g>;
}

function Ruler({ len, z }: { len: number; z: number }) {
  const step = z < 4 ? 5 : 1;
  const ticks = [];
  for (let mm = 0; mm <= len + 0.001; mm += step) {
    const major = mm % 10 === 0, mid = mm % 5 === 0;
    ticks.push(<line key={mm} x1={mm * z} x2={mm * z} y1={major ? 4 : mid ? 9 : 12} y2={16} />);
    if (major && (z >= 3 || mm % 20 === 0)) ticks.push(<text key={`t${mm}`} x={mm * z + 3} y={10}>{mm}</text>);
  }
  return <svg className="ruler" width={len * z + 1} height={18}>{ticks}</svg>;
}
