import { useEffect, useState } from "react";
import {
  Barcode, Circle, FilePlus2, Grid3x3, Image as ImageIcon, Magnet, Minus, Printer, QrCode, Redo2, Save, Shapes,
  Square, Star, Type, Undo2, ZoomIn, ZoomOut, Maximize2, AlertTriangle, ChevronDown, Sparkles,
} from "lucide-react";
import Canvas from "../components/Canvas";
import Inspector from "../components/Inspector";
import PrintDialog from "../components/PrintDialog";
import AiDialog from "../components/AiDialog";
import { api } from "../lib/api";
import { emptyDoc, newElement, tapeOf, useEditor, useMeta } from "../lib/store";
import type { Element, ElementType } from "../lib/types";
import { usePreview } from "../lib/usePreview";

let clipboard: Element[] = [];

export default function EditorPage({ onToast }: { onToast: (m: string) => void }) {
  const { doc, selection, past, future, templateRef, dirty, zoom, showGrid, snap } = useEditor();
  const ed = useEditor.getState;
  const { preview, error, busy } = usePreview(doc);
  const [printing, setPrinting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [shapesOpen, setShapesOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const status = useMeta((s) => s.status);

  const add = (type: ElementType, extra: Partial<Element> = {}) => {
    ed().add(newElement(type, doc, extra));
    setShapesOpen(false);
  };

  // ------------------------------------------------------------------ keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const typing = t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable;
      const mod = e.metaKey || e.ctrlKey;
      const s = ed();
      const k = e.key.toLowerCase();
      if (mod && k === "p") { e.preventDefault(); setPrinting(true); return; }
      if (mod && k === "s") { e.preventDefault(); setSaving(true); return; }
      if (typing || document.querySelector(".modal-backdrop")) return;
      if (mod && k === "z") { e.preventDefault(); if (e.shiftKey) { s.redo(); } else { s.undo(); } return; }
      if (mod && k === "y") { e.preventDefault(); s.redo(); return; }
      if (mod && k === "d") { e.preventDefault(); s.duplicate(s.selection); return; }
      if (mod && k === "a") { e.preventDefault(); s.select(s.doc.elements.map((x) => x.id)); return; }
      if (mod && k === "c") { clipboard = s.doc.elements.filter((x) => s.selection.includes(x.id)); return; }
      if (mod && k === "x") { clipboard = s.doc.elements.filter((x) => s.selection.includes(x.id)); s.remove(s.selection); return; }
      if (mod && k === "v") { if (clipboard.length) s.paste(clipboard); return; }
      if (mod && (k === "=" || k === "+")) { e.preventDefault(); s.setZoom(Math.min(60, (s.zoom ?? 8) * 1.25)); return; }
      if (mod && k === "-") { e.preventDefault(); s.setZoom(Math.max(1.5, (s.zoom ?? 8) / 1.25)); return; }
      if (mod && k === "0") { e.preventDefault(); s.setZoom(null); return; }
      if (k === "escape") { s.select([]); return; }
      if (k === "backspace" || k === "delete") { e.preventDefault(); s.remove(s.selection); return; }
      if (k.startsWith("arrow") && s.selection.length) {
        e.preventDefault();
        const step = e.shiftKey ? 1 : 0.1;
        const dx = k === "arrowleft" ? -step : k === "arrowright" ? step : 0;
        const dy = k === "arrowup" ? -step : k === "arrowdown" ? step : 0;
        s.setDoc((d) => ({ ...d, elements: d.elements.map((x) => {
          if (!s.selection.includes(x.id) || x.locked) return x;
          return x.type === "line" ? { ...x, x: x.x + dx, y: x.y + dy, x2: x.x2 + dx, y2: x.y2 + dy } : { ...x, x: x.x + dx, y: x.y + dy };
        }) }), "nudge");
        return;
      }
      if (!mod && !e.altKey) {
        if (k === "k") { e.preventDefault(); setAiOpen(true); return; }
        const map: Record<string, ElementType> = { t: "text", r: "rect", l: "line", q: "qr", b: "barcode", i: "icon" };
        if (map[k]) { e.preventDefault(); add(map[k]); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc]);

  const newDoc = () => {
    if (dirty && !confirm("Ungespeicherte Änderungen verwerfen?")) return;
    ed().load(emptyDoc(status?.tape_key ?? doc.tape), null);
  };

  const loadedMismatch = status?.tape_key && status.tape_key !== doc.tape;

  return (
    <div className="editor">
      <div className="toolbar">
        <div className="tool-group">
          <button className="tool" onClick={newDoc} title="Neues Etikett"><FilePlus2 size={18} /><span>Neu</span></button>
          <button className="tool" onClick={() => ed().undo()} disabled={!past.length} title="Rückgängig (⌘Z)"><Undo2 size={18} /></button>
          <button className="tool" onClick={() => ed().redo()} disabled={!future.length} title="Wiederholen (⇧⌘Z)"><Redo2 size={18} /></button>
        </div>
        <div className="tool-group">
          <button className="tool ai-tool" onClick={() => setAiOpen(true)} title="Etikett mit KI erstellen (K)"><Sparkles size={18} /><span>KI</span></button>
        </div>
        <div className="tool-group insert">
          <button className="tool" onClick={() => add("text")} title="Text (T)"><Type size={18} /><span>Text</span></button>
          <button className="tool" onClick={() => add("icon")} title="Symbol (I)"><Star size={18} /><span>Symbol</span></button>
          <button className="tool" onClick={() => add("qr")} title="QR-Code (Q)"><QrCode size={18} /><span>QR</span></button>
          <button className="tool" onClick={() => add("barcode")} title="Barcode (B)"><Barcode size={18} /><span>Barcode</span></button>
          <button className="tool" onClick={() => add("image")} title="Grafik / Logo"><ImageIcon size={18} /><span>Grafik</span></button>
          <div className="menu-wrap">
            <button className="tool" onClick={() => setShapesOpen((v) => !v)} title="Formen & Rahmen"><Shapes size={18} /><span>Formen</span><ChevronDown size={12} /></button>
            {shapesOpen && (
              <div className="menu" onMouseLeave={() => setShapesOpen(false)}>
                <button onClick={() => add("rect")}><Square size={16} /> Rechteck</button>
                <button onClick={() => add("rect", { radius_mm: 3 } as Partial<Element>)}><Square size={16} /> Abgerundet</button>
                <button onClick={() => add("ellipse")}><Circle size={16} /> Ellipse / Kreis</button>
                <button onClick={() => add("line")}><Minus size={16} /> Linie</button>
                <hr />
                <FrameButton style="solid" label="Rahmen" onAdd={add} />
                <FrameButton style="double" label="Doppelrahmen" onAdd={add} />
                <FrameButton style="dashed" label="Gestrichelter Rahmen" onAdd={add} />
                <FrameButton style="rounded" label="Pillenrahmen" onAdd={add} />
              </div>
            )}
          </div>
        </div>
        <div className="tool-group right">
          <button className={`tool ${showGrid ? "active" : ""}`} onClick={() => ed().toggle("showGrid")} title="Raster (0,5 mm Einrasten)"><Grid3x3 size={18} /></button>
          <button className={`tool ${snap ? "active" : ""}`} onClick={() => ed().toggle("snap")} title="Magnetische Hilfslinien (Alt hält aus)"><Magnet size={18} /></button>
          <button className="tool" onClick={() => ed().setZoom(Math.max(1.5, (zoom ?? 8) / 1.25))} title="Verkleinern (⌘-)"><ZoomOut size={18} /></button>
          <button className="tool" onClick={() => ed().setZoom(null)} title="Einpassen (⌘0)"><Maximize2 size={18} /></button>
          <button className="tool" onClick={() => ed().setZoom(Math.min(60, (zoom ?? 8) * 1.25))} title="Vergrößern (⌘+)"><ZoomIn size={18} /></button>
          <button className="tool" onClick={() => setSaving(true)} title="Als Vorlage speichern (⌘S)"><Save size={18} /><span>Speichern</span></button>
          <button className="btn primary" onClick={() => setPrinting(true)} title="Drucken (⌘P)"><Printer size={16} /> Drucken</button>
        </div>
      </div>

      <div className="editor-body">
        <div className="canvas-col">
          <div className="doc-title">
            <span>{templateRef ? templateRef.name : "Neues Etikett"}{dirty && templateRef ? " •" : ""}</span>
            {templateRef && <small>{templateRef.category}</small>}
          </div>
          <Canvas preview={preview} busy={busy} />
          <div className="status-strip">
            {error ? <span className="warn"><AlertTriangle size={14} /> {error.message}</span>
              : preview?.warnings.map((w) => <span key={w} className="warn"><AlertTriangle size={14} /> {w}</span>)}
            {loadedMismatch && <span className="warn"><AlertTriangle size={14} /> Eingelegt: {tapeOf(status!.tape_key!)?.label}</span>}
            {preview && !error && (
              <span className="muted">
                Druck {preview.print_length_mm.toFixed(1)} mm · Etikett {preview.total_length_mm.toFixed(1)} mm · {preview.raster_lines} Rasterzeilen
              </span>
            )}
            {selection.length === 0 && !doc.elements.length && <span className="muted">Tipp: Vorlage wählen oder mit „Text“ beginnen.</span>}
          </div>
        </div>
        <aside className="inspector-col"><Inspector /></aside>
      </div>

      {printing && (
        <PrintDialog document={doc} title={templateRef?.name} templateId={templateRef && !dirty ? templateRef.id : null}
                     labelLengthMm={preview?.total_length_mm ?? 30} onClose={() => setPrinting(false)} />
      )}
      {aiOpen && <AiDialog onClose={() => setAiOpen(false)} />}
      {saving && <SaveDialog onClose={() => setSaving(false)} onToast={onToast} />}
    </div>
  );
}

function FrameButton({ style, label, onAdd }: { style: string; label: string; onAdd: (t: ElementType, e: Partial<Element>) => void }) {
  const doc = useEditor((s) => s.doc);
  const tape = tapeOf(doc.tape);
  const add = () => {
    const top = (tape?.offset_mm ?? 0.7) + 0.35, h = (tape?.print_mm ?? 10.5) - 0.7;
    const len = Math.max(30, ...doc.elements.map((e) => (e.type === "line" ? e.x2 : e.x + e.w) + 1));
    onAdd("rect", { x: doc.margin_mm + 0.3, y: top, w: len - doc.margin_mm - 0.3, h,
                    style: style === "rounded" ? "solid" : style, radius_mm: style === "rounded" ? h / 2 : 1,
                    stroke_mm: 0.3 } as Partial<Element>);
    const s = useEditor.getState();
    s.order(s.selection[0], "bottom");
  };
  return <button onClick={add}><Square size={16} /> {label}</button>;
}

function SaveDialog({ onClose, onToast }: { onClose: () => void; onToast: (m: string) => void }) {
  const { doc, templateRef, markSaved } = useEditor();
  const [name, setName] = useState(templateRef && !templateRef.builtin ? templateRef.name : templateRef ? `${templateRef.name} (eigene)` : "");
  const [category, setCategory] = useState(templateRef?.category ?? "Eigene");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const canOverwrite = !!templateRef;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const save = async (asNew: boolean) => {
    if (!name.trim()) { setErr("Bitte einen Namen eingeben"); return; }
    setBusy(true);
    try {
      const t = asNew || !templateRef
        ? await api.createTemplate({ name, category, document: doc })
        : await api.updateTemplate(templateRef.id, { name, category, document: doc, description: "" });
      markSaved({ id: t.id, name: t.name, category: t.category, builtin: !!t.builtin });
      onToast(`„${t.name}“ gespeichert`);
      onClose();
    } catch (e) {
      setErr((e as Error).message);
    } finally { setBusy(false); }
  };

  return (
    <div className="modal-backdrop" onPointerDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal small">
        <header className="modal-head"><h2><Save size={18} /> Als Vorlage speichern</h2></header>
        <label className="field wide"><span className="field-label">Name</span>
          <input autoFocus value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && save(!canOverwrite)} /></label>
        <label className="field wide"><span className="field-label">Kategorie</span>
          <input value={category} onChange={(e) => setCategory(e.target.value)} list="categories" /></label>
        {err && <p className="notice error">{err}</p>}
        <footer className="modal-foot">
          <button className="btn" onClick={onClose}>Abbrechen</button>
          {canOverwrite && <button className="btn" disabled={busy} onClick={() => save(false)}>„{templateRef!.name}“ überschreiben</button>}
          <button className="btn primary" disabled={busy} onClick={() => save(true)}>Als neue Vorlage</button>
        </footer>
      </div>
    </div>
  );
}
