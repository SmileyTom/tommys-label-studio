import { useEffect, useRef, useState } from "react";
import {
  AlignCenterHorizontal, AlignCenterVertical, AlignEndHorizontal, AlignEndVertical, AlignStartHorizontal,
  AlignStartVertical, ArrowDownToLine, ArrowUpToLine, ChevronDown, ChevronUp, Copy, Eye, EyeOff, Lock,
  RotateCw, Trash2, Unlock, AlignLeft, AlignCenter, AlignRight, Bold, Italic, CaseUpper,
} from "lucide-react";
import { api } from "../lib/api";
import { BUILTIN_VARS, autoLength, bbox, elementLabel, placeholdersOf, tapeOf, useEditor, useMeta } from "../lib/store";
import type { BoxEl, Element, LabelDocument, LineEl } from "../lib/types";
import { Field, NumberInput, Section, Segmented, Toggle } from "./fields";
import { AssetPicker, IconPicker } from "./Pickers";

export default function Inspector() {
  const { doc, selection } = useEditor();
  const sel = doc.elements.filter((e) => selection.includes(e.id));
  if (sel.length === 0) return <DocumentPanel doc={doc} />;
  if (sel.length > 1) return <MultiPanel els={sel} />;
  return <ElementPanel el={sel[0]} />;
}

// =========================================================================== document

function DocumentPanel({ doc }: { doc: LabelDocument }) {
  const { tapes, status } = useMeta();
  const setDoc = useEditor((s) => s.setDoc);
  const [adapt, setAdapt] = useState(true);
  const [busy, setBusy] = useState(false);
  const loaded = status?.tape_key;
  const tape = tapeOf(doc.tape);
  const placeholders = placeholdersOf(doc).filter((p) => !BUILTIN_VARS.includes(p));

  const changeTape = async (key: string) => {
    if (key === doc.tape) return;
    if (adapt && doc.elements.length) {
      setBusy(true);
      try {
        const scaled = await api.adapt(doc, key);
        setDoc(() => scaled);
      } finally { setBusy(false); }
    } else {
      setDoc((d) => ({ ...d, tape: key }));
    }
  };

  return (
    <div className="inspector">
      <Section title="Band">
        <div className="tape-chips">
          {tapes.filter((t) => t.family === "tze").map((t) => (
            <button key={t.key} disabled={busy} className={`chip ${t.key === doc.tape ? "active" : ""}`}
                    onClick={() => changeTape(t.key)}>
              {t.label}{t.key === loaded && <span className="dot ok" title="eingelegt" />}
            </button>
          ))}
        </div>
        <details className="more">
          <summary>Schrumpfschläuche</summary>
          <div className="tape-chips">
            {tapes.filter((t) => t.family !== "tze").map((t) => (
              <button key={t.key} className={`chip ${t.key === doc.tape ? "active" : ""}`} onClick={() => changeTape(t.key)}>
                {t.width_mm} mm
              </button>
            ))}
          </div>
        </details>
        <Toggle checked={adapt} onChange={setAdapt} label="Inhalt beim Wechsel mitskalieren" />
        {loaded && loaded !== doc.tape && (
          <p className="notice warn">Eingelegt ist {tapeOf(loaded)?.label}. <button className="link" onClick={() => changeTape(loaded)}>Übernehmen</button></p>
        )}
        {status?.online && !loaded && <p className="notice">Eingelegtes Band: unbekannt</p>}
        {tape && <p className="muted small">Bedruckbar {tape.print_mm.toFixed(1)} von {tape.physical_mm.toFixed(1)} mm Bandbreite</p>}
      </Section>

      <Section title="Länge">
        <Segmented value={doc.length_mm ? "fixed" : "auto"}
                   options={[{ value: "auto", label: "Automatisch" }, { value: "fixed", label: "Fest" }]}
                   onChange={(v) => setDoc((d) => ({ ...d, length_mm: v === "auto" ? null : Math.round(autoLength(d)) }))} />
        <div className="grid2">
          {doc.length_mm ? (
            <Field label="Länge"><NumberInput value={doc.length_mm} min={8} max={1000} step={1} unit="mm"
                    onChange={(v) => setDoc((d) => ({ ...d, length_mm: v }), "len")} /></Field>
          ) : (
            <Field label="Länge"><span className="readonly">{autoLength(doc).toFixed(1)} mm</span></Field>
          )}
          <Field label="Rand"><NumberInput value={doc.margin_mm} min={1} max={127} step={0.5} unit="mm"
                  onChange={(v) => setDoc((d) => ({ ...d, margin_mm: v }), "margin")} /></Field>
        </div>
        <p className="muted small">Rand = unbedruckter Vorschub vor und nach dem Inhalt (mind. 1 mm). Kleinere Ränder sparen Band.</p>
      </Section>

      <Section title="Qualität">
        <Toggle checked={doc.high_res} onChange={(v) => setDoc((d) => ({ ...d, high_res: v }))}
                label="Hohe Auflösung (360 × 720 dpi)" hint="Nur laminierte Bänder, druckt langsamer" />
      </Section>

      {placeholders.length > 0 && (
        <Section title="Platzhalter (Vorschauwerte)">
          {placeholders.map((p) => (
            <Field key={p} label={`{{${p}}}`} wide>
              <input value={doc.variables[p] ?? ""} placeholder="Beispielwert"
                     onChange={(e) => setDoc((d) => ({ ...d, variables: { ...d.variables, [p]: e.target.value } }), `var:${p}`)} />
            </Field>
          ))}
          <p className="muted small">Werte werden beim Seriendruck oder per API ersetzt. Immer verfügbar: {"{{datum}}"}, {"{{uhrzeit}}"}, {"{{jahr}}"}.</p>
        </Section>
      )}
      <p className="muted small hint-empty">Element auswählen, um es zu bearbeiten. Mehrfachauswahl mit ⇧-Klick oder Rahmen ziehen.</p>
    </div>
  );
}

// =========================================================================== multi selection

function alignEls(els: Element[], mode: string, doc: LabelDocument): Record<string, Partial<Element>> {
  const tape = tapeOf(doc.tape);
  const len = autoLength(doc);
  const boxes = els.map(bbox);
  const single = els.length === 1;
  const ref = single
    ? { x: doc.margin_mm, y: tape?.offset_mm ?? 0, w: len - 2 * doc.margin_mm, h: tape?.print_mm ?? 10 }
    : (() => {
        const x = Math.min(...boxes.map((b) => b.x)), y = Math.min(...boxes.map((b) => b.y));
        return { x, y, w: Math.max(...boxes.map((b) => b.x + b.w)) - x, h: Math.max(...boxes.map((b) => b.y + b.h)) - y };
      })();
  const out: Record<string, Partial<Element>> = {};
  els.forEach((el, i) => {
    const b = boxes[i];
    let dx = 0, dy = 0;
    if (mode === "left") dx = ref.x - b.x;
    if (mode === "hcenter") dx = ref.x + ref.w / 2 - (b.x + b.w / 2);
    if (mode === "right") dx = ref.x + ref.w - (b.x + b.w);
    if (mode === "top") dy = ref.y - b.y;
    if (mode === "vcenter") dy = ref.y + ref.h / 2 - (b.y + b.h / 2);
    if (mode === "bottom") dy = ref.y + ref.h - (b.y + b.h);
    out[el.id] = el.type === "line"
      ? { x: el.x + dx, y: el.y + dy, x2: el.x2 + dx, y2: el.y2 + dy }
      : { x: el.x + dx, y: el.y + dy };
  });
  if (mode === "distribute" && els.length > 2) {
    const order = els.map((el, i) => ({ el, b: boxes[i] })).sort((a, b) => a.b.x - b.b.x);
    const total = order.reduce((s, o) => s + o.b.w, 0);
    const gap = (ref.w - total) / (order.length - 1);
    let x = ref.x;
    for (const o of order) {
      const dx = x - o.b.x;
      out[o.el.id] = o.el.type === "line" ? { x: o.el.x + dx, x2: o.el.x2 + dx } : { x: o.el.x + dx };
      x += o.b.w + gap;
    }
  }
  return out;
}

function AlignBar({ els }: { els: Element[] }) {
  const doc = useEditor((s) => s.doc);
  const setDoc = useEditor((s) => s.setDoc);
  const apply = (mode: string) => {
    const patch = alignEls(els, mode, doc);
    setDoc((d) => ({ ...d, elements: d.elements.map((e) => (patch[e.id] ? ({ ...e, ...patch[e.id] } as Element) : e)) }));
  };
  const B = ({ m, t, children }: { m: string; t: string; children: React.ReactNode }) =>
    <button className="icon-btn" title={t} onClick={() => apply(m)}>{children}</button>;
  return (
    <div className="align-bar">
      <B m="left" t="Links ausrichten"><AlignStartVertical size={16} /></B>
      <B m="hcenter" t="Horizontal zentrieren"><AlignCenterVertical size={16} /></B>
      <B m="right" t="Rechts ausrichten"><AlignEndVertical size={16} /></B>
      <B m="top" t="Oben ausrichten"><AlignStartHorizontal size={16} /></B>
      <B m="vcenter" t="Vertikal zentrieren"><AlignCenterHorizontal size={16} /></B>
      <B m="bottom" t="Unten ausrichten"><AlignEndHorizontal size={16} /></B>
      {els.length > 2 && <button className="btn small" onClick={() => apply("distribute")}>Verteilen</button>}
    </div>
  );
}

function MultiPanel({ els }: { els: Element[] }) {
  const { remove, duplicate } = useEditor.getState();
  return (
    <div className="inspector">
      <Section title={`${els.length} Elemente`}>
        <AlignBar els={els} />
        <div className="row-actions">
          <button className="btn" onClick={() => duplicate(els.map((e) => e.id))}><Copy size={15} /> Duplizieren</button>
          <button className="btn danger" onClick={() => remove(els.map((e) => e.id))}><Trash2 size={15} /> Löschen</button>
        </div>
      </Section>
    </div>
  );
}

// =========================================================================== single element

function ElementPanel({ el }: { el: Element }) {
  const update = useEditor((s) => s.updateEl);
  const { remove, duplicate, order } = useEditor.getState();
  const set = (patch: Partial<Element>, key?: string) => update(el.id, patch, key);

  return (
    <div className="inspector">
      <Section title={elementLabel[el.type]} actions={
        <div className="head-actions">
          <button className="icon-btn" title={el.locked ? "Entsperren" : "Sperren"} onClick={() => set({ locked: !el.locked })}>
            {el.locked ? <Lock size={15} /> : <Unlock size={15} />}</button>
          <button className="icon-btn" title={el.hidden ? "Einblenden" : "Ausblenden"} onClick={() => set({ hidden: !el.hidden })}>
            {el.hidden ? <EyeOff size={15} /> : <Eye size={15} />}</button>
          <button className="icon-btn" title="Duplizieren (⌘D)" onClick={() => duplicate([el.id])}><Copy size={15} /></button>
          <button className="icon-btn danger" title="Löschen (⌫)" onClick={() => remove([el.id])}><Trash2 size={15} /></button>
        </div>
      }>
        {el.type === "text" && <TextProps el={el} set={set} />}
        {el.type === "qr" && <QrProps el={el} set={set} />}
        {el.type === "barcode" && <BarcodeProps el={el} set={set} />}
        {el.type === "icon" && <IconProps el={el} set={set} />}
        {el.type === "image" && <ImageProps el={el} set={set} />}
        {(el.type === "rect" || el.type === "ellipse") && <ShapeProps el={el} set={set} />}
        {el.type === "line" && <LineProps el={el} set={set} />}
      </Section>

      <Section title="Position & Größe">
        {el.type === "line" ? (
          <div className="grid2">
            <Field label="X1"><NumberInput value={el.x} unit="mm" onChange={(v) => set({ x: v }, "x")} /></Field>
            <Field label="Y1"><NumberInput value={el.y} unit="mm" onChange={(v) => set({ y: v }, "y")} /></Field>
            <Field label="X2"><NumberInput value={el.x2} unit="mm" onChange={(v) => set({ x2: v } as Partial<LineEl>, "x2")} /></Field>
            <Field label="Y2"><NumberInput value={el.y2} unit="mm" onChange={(v) => set({ y2: v } as Partial<LineEl>, "y2")} /></Field>
          </div>
        ) : (
          <>
            <div className="grid2">
              <Field label="X"><NumberInput value={el.x} unit="mm" onChange={(v) => set({ x: v }, "x")} /></Field>
              <Field label="Y"><NumberInput value={el.y} unit="mm" onChange={(v) => set({ y: v }, "y")} /></Field>
              <Field label="Breite"><NumberInput value={el.w} min={0.5} unit="mm" onChange={(v) => set({ w: v }, "w")} /></Field>
              <Field label="Höhe"><NumberInput value={el.h} min={0.5} unit="mm" onChange={(v) => set({ h: v }, "h")} /></Field>
            </div>
            <div className="rot-row">
              <Field label="Drehung"><NumberInput value={el.rotation} step={1} digits={0} unit="°"
                       onChange={(v) => set({ rotation: ((v % 360) + 360) % 360 }, "rot")} /></Field>
              <button className="btn small" onClick={() => set({ rotation: (el.rotation + 90) % 360 })}><RotateCw size={14} /> 90°</button>
            </div>
          </>
        )}
        <AlignBar els={[el]} />
      </Section>

      <Section title="Darstellung">
        <Segmented value={el.color}
                   options={[{ value: "ink", label: "Drucken" }, { value: "paper", label: "Aussparen", title: "Weiß auf gefüllter Fläche" }]}
                   onChange={(v) => set({ color: v })} />
        <div className="row-actions">
          <button className="icon-btn" title="Ganz nach vorn" onClick={() => order(el.id, "top")}><ArrowUpToLine size={15} /></button>
          <button className="icon-btn" title="Nach vorn" onClick={() => order(el.id, "up")}><ChevronUp size={15} /></button>
          <button className="icon-btn" title="Nach hinten" onClick={() => order(el.id, "down")}><ChevronDown size={15} /></button>
          <button className="icon-btn" title="Ganz nach hinten" onClick={() => order(el.id, "bottom")}><ArrowDownToLine size={15} /></button>
        </div>
      </Section>
    </div>
  );
}

type Setter<T> = (patch: Partial<T>, key?: string) => void;

function FontSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const fonts = useMeta((s) => s.fonts);
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} style={{ fontFamily: `'${value}'` }}>
      {fonts.map((f) => <option key={f.name} value={f.name} style={{ fontFamily: `'${f.name}'` }}>{f.name} · {f.category}</option>)}
    </select>
  );
}

function TextProps({ el, set }: { el: Extract<Element, { type: "text" }>; set: Setter<Extract<Element, { type: "text" }>> }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const fonts = useMeta((s) => s.fonts);
  const font = fonts.find((f) => f.name === el.font);
  useEffect(() => {
    const h = (e: Event) => { if ((e as CustomEvent).detail === el.id) { ref.current?.focus(); ref.current?.select(); } };
    window.addEventListener("ls:edit-text", h);
    return () => window.removeEventListener("ls:edit-text", h);
  }, [el.id]);
  const [wmin, wmax] = font?.weights ?? [400, 400];
  return (
    <>
      <textarea ref={ref} className="text-input" rows={Math.min(5, el.text.split("\n").length + 1)} value={el.text}
                onChange={(e) => set({ text: e.target.value }, "text")} placeholder="Text oder {{platzhalter}}" />
      <Field label="Schrift" wide><FontSelect value={el.font} onChange={(v) => set({ font: v })} /></Field>
      <div className="grid2">
        <Field label="Größe"><NumberInput value={el.size_pt} min={2} max={400} step={0.5} unit="pt" onChange={(v) => set({ size_pt: v }, "size")} /></Field>
        <Field label="Stärke">
          <select value={el.weight} disabled={wmin === wmax} onChange={(e) => set({ weight: +e.target.value })}>
            {[100, 200, 300, 400, 500, 600, 700, 800, 900].filter((w) => w >= wmin && w <= wmax).map((w) =>
              <option key={w} value={w}>{WEIGHTS[w]}</option>)}
            {(el.weight < wmin || el.weight > wmax) && <option value={el.weight}>{el.weight}</option>}
          </select>
        </Field>
      </div>
      <div className="text-tools">
        <Segmented value={el.align} onChange={(v) => set({ align: v })} options={[
          { value: "left", label: <AlignLeft size={15} />, title: "Links" },
          { value: "center", label: <AlignCenter size={15} />, title: "Zentriert" },
          { value: "right", label: <AlignRight size={15} />, title: "Rechts" }]} />
        <button className={`icon-btn ${el.weight >= 700 ? "active" : ""}`} title="Fett" disabled={wmax < 700}
                onClick={() => set({ weight: el.weight >= 700 ? 400 : Math.min(700, wmax) })}><Bold size={15} /></button>
        <button className={`icon-btn ${el.italic ? "active" : ""}`} title="Kursiv" disabled={!font?.italic}
                onClick={() => set({ italic: !el.italic })}><Italic size={15} /></button>
        <button className={`icon-btn ${el.uppercase ? "active" : ""}`} title="Großbuchstaben"
                onClick={() => set({ uppercase: !el.uppercase })}><CaseUpper size={15} /></button>
      </div>
      <Field label="Vertikal" wide>
        <Segmented value={el.valign} onChange={(v) => set({ valign: v })} options={[
          { value: "top", label: "Oben" }, { value: "middle", label: "Mitte" }, { value: "bottom", label: "Unten" }]} />
      </Field>
      <Field label="Größe automatisch" wide>
        <Segmented value={el.fit} onChange={(v) => set({ fit: v })} options={[
          { value: "none", label: "Fest", title: "Schriftgröße exakt verwenden" },
          { value: "shrink", label: "Verkleinern", title: "Bei Bedarf verkleinern, damit der Text in den Rahmen passt" },
          { value: "fill", label: "Ausfüllen", title: "Text füllt den Rahmen" }]} />
      </Field>
      <div className="grid2">
        <Field label="Zeilenabstand"><NumberInput value={el.line_height} min={0.6} max={3} step={0.05} digits={2} onChange={(v) => set({ line_height: v }, "lh")} /></Field>
        <Field label="Laufweite"><NumberInput value={el.letter_spacing} min={-0.2} max={1} step={0.01} digits={2} unit="em" onChange={(v) => set({ letter_spacing: v }, "ls")} /></Field>
      </div>
    </>
  );
}

const WEIGHTS: Record<number, string> = { 100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Regular", 500: "Medium",
  600: "Semibold", 700: "Bold", 800: "ExtraBold", 900: "Black" };

function QrProps({ el, set }: { el: Extract<Element, { type: "qr" }>; set: Setter<Extract<Element, { type: "qr" }>> }) {
  return (
    <>
      <textarea className="text-input" rows={2} value={el.data} onChange={(e) => set({ data: e.target.value }, "data")}
                placeholder="URL, Text oder {{platzhalter}}" />
      <Field label="Fehlerkorrektur" wide>
        <Segmented value={el.ecc} onChange={(v) => set({ ecc: v })} options={[
          { value: "L", label: "L 7 %" }, { value: "M", label: "M 15 %" }, { value: "Q", label: "Q 25 %" }, { value: "H", label: "H 30 %" }]} />
      </Field>
      <p className="muted small">Module werden auf ganze Druckpunkte gerastert – für sichere Lesbarkeit mind. ~0,4 mm pro Modul.</p>
    </>
  );
}

function BarcodeProps({ el, set }: { el: Extract<Element, { type: "barcode" }>; set: Setter<Extract<Element, { type: "barcode" }>> }) {
  return (
    <>
      <input className="text-input" value={el.data} onChange={(e) => set({ data: e.target.value }, "data")} placeholder="Inhalt oder {{platzhalter}}" />
      <Field label="Typ" wide>
        <select value={el.symbology} onChange={(e) => set({ symbology: e.target.value as typeof el.symbology })}>
          <option value="code128">Code 128 (Text & Zahlen)</option>
          <option value="code39">Code 39</option>
          <option value="ean13">EAN-13</option>
          <option value="ean8">EAN-8</option>
          <option value="upca">UPC-A</option>
          <option value="itf">ITF (2 aus 5)</option>
        </select>
      </Field>
      <Toggle checked={el.show_text} onChange={(v) => set({ show_text: v })} label="Klartext anzeigen" />
    </>
  );
}

function IconProps({ el, set }: { el: Extract<Element, { type: "icon" }>; set: Setter<Extract<Element, { type: "icon" }>> }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="icon-current" onClick={() => setOpen(true)}>
        <img src={api.iconUrl(el.icon, 64)} alt="" width={32} height={32} /><span>{el.icon}</span><small>Ändern</small>
      </button>
      {open && <IconPicker value={el.icon} onClose={() => setOpen(false)} onPick={(n) => { set({ icon: n }); setOpen(false); }} />}
      <Toggle checked={el.filled} onChange={(v) => set({ filled: v })} label="Gefüllt" />
      <Field label="Strichstärke" wide>
        <Segmented value={String(el.weight)} onChange={(v) => set({ weight: +v })} options={[
          { value: "200", label: "Fein" }, { value: "400", label: "Normal" }, { value: "700", label: "Kräftig" }]} />
      </Field>
    </>
  );
}

function ImageProps({ el, set }: { el: Extract<Element, { type: "image" }>; set: Setter<Extract<Element, { type: "image" }>> }) {
  return (
    <>
      <AssetPicker value={el.asset_id} onPick={(a) => set({ asset_id: a.id, h: +(el.w * a.height / a.width).toFixed(2) })} />
      <Field label="Umsetzung" wide>
        <Segmented value={el.mode} onChange={(v) => set({ mode: v })} options={[
          { value: "threshold", label: "Schwellwert", title: "Für Logos und Strichgrafiken" },
          { value: "dither", label: "Raster", title: "Für Fotos (Floyd-Steinberg)" }]} />
      </Field>
      {el.mode === "threshold" && (
        <Field label={`Schwelle ${el.threshold}`} wide>
          <input type="range" min={1} max={254} value={el.threshold} onChange={(e) => set({ threshold: +e.target.value }, "thr")} />
        </Field>
      )}
      <Field label="Einpassen" wide>
        <Segmented value={el.fit} onChange={(v) => set({ fit: v })} options={[
          { value: "contain", label: "Einpassen" }, { value: "cover", label: "Füllen" }, { value: "stretch", label: "Strecken" }]} />
      </Field>
      <Toggle checked={el.invert} onChange={(v) => set({ invert: v })} label="Invertieren" />
    </>
  );
}

function ShapeProps({ el, set }: { el: Extract<BoxEl, { type: "rect" | "ellipse" }>; set: Setter<Extract<BoxEl, { type: "rect" | "ellipse" }>> }) {
  return (
    <>
      <Toggle checked={el.fill} onChange={(v) => set({ fill: v })} label="Gefüllt" />
      {!el.fill && <Field label="Linienstärke" wide><NumberInput value={el.stroke_mm} min={0.1} max={20} step={0.05} digits={2} unit="mm" onChange={(v) => set({ stroke_mm: v }, "stroke")} /></Field>}
      {el.type === "rect" && (
        <>
          <Field label="Eckenradius" wide><NumberInput value={el.radius_mm} min={0} max={50} step={0.25} digits={2} unit="mm" onChange={(v) => set({ radius_mm: v } as never, "radius")} /></Field>
          {!el.fill && (
            <Field label="Stil" wide>
              <Segmented value={el.style} onChange={(v) => set({ style: v } as never)} options={[
                { value: "solid", label: "Linie" }, { value: "double", label: "Doppelt" }, { value: "dashed", label: "Strich" }, { value: "dotted", label: "Punkt" }]} />
            </Field>
          )}
        </>
      )}
    </>
  );
}

function LineProps({ el, set }: { el: LineEl; set: Setter<LineEl> }) {
  return (
    <>
      <Field label="Linienstärke" wide><NumberInput value={el.stroke_mm} min={0.1} max={20} step={0.05} digits={2} unit="mm" onChange={(v) => set({ stroke_mm: v }, "stroke")} /></Field>
      <Field label="Stil" wide>
        <Segmented value={el.style} onChange={(v) => set({ style: v })} options={[
          { value: "solid", label: "Linie" }, { value: "dashed", label: "Strich" }, { value: "dotted", label: "Punkt" }]} />
      </Field>
      <p className="muted small">⇧ beim Ziehen eines Endpunkts: waagerecht/senkrecht</p>
    </>
  );
}
