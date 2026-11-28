import { create } from "zustand";
import type { Element, ElementType, FontInfo, LabelDocument, PrinterStatus, Tape } from "./types";
import { uid } from "./api";

const DOC_KEY = "labelstudio.document";
const TPL_KEY = "labelstudio.templateRef";
const HISTORY_LIMIT = 100;

export const emptyDoc = (tape = "12"): LabelDocument => ({
  version: 1, tape, length_mm: null, margin_mm: 2, high_res: false, elements: [], variables: {},
});

export interface TemplateRef { id: string; name: string; category: string; builtin: boolean }

interface MetaState {
  tapes: Tape[];
  fonts: FontInfo[];
  status: PrinterStatus | null;
  statusError: string | null;
  setMeta: (p: Partial<Pick<MetaState, "tapes" | "fonts" | "status" | "statusError">>) => void;
}

export const useMeta = create<MetaState>((set) => ({
  tapes: [], fonts: [], status: null, statusError: null,
  setMeta: (p) => set(p),
}));

export const tapeOf = (key: string): Tape | undefined => useMeta.getState().tapes.find((t) => t.key === key);

interface EditorState {
  doc: LabelDocument;
  selection: string[];
  past: LabelDocument[];
  future: LabelDocument[];
  templateRef: TemplateRef | null;
  dirty: boolean;
  zoom: number | null; // px per mm, null = fit
  showGrid: boolean;
  snap: boolean;
  lastKey: string | null;
  lastAt: number;

  load: (doc: LabelDocument, ref?: TemplateRef | null) => void;
  setDoc: (fn: (d: LabelDocument) => LabelDocument, coalesceKey?: string) => void;
  begin: () => void;                      // snapshot for an interactive gesture
  live: (fn: (d: LabelDocument) => LabelDocument) => void; // change without new history entry
  updateEl: (id: string, patch: Partial<Element>, coalesceKey?: string) => void;
  add: (el: Element) => void;
  remove: (ids: string[]) => void;
  duplicate: (ids: string[]) => void;
  paste: (els: Element[]) => void;
  order: (id: string, dir: "up" | "down" | "top" | "bottom") => void;
  select: (ids: string[]) => void;
  undo: () => void;
  redo: () => void;
  setZoom: (z: number | null) => void;
  toggle: (k: "showGrid" | "snap") => void;
  markSaved: (ref: TemplateRef) => void;
}

function persist(doc: LabelDocument, ref: TemplateRef | null) {
  try {
    localStorage.setItem(DOC_KEY, JSON.stringify(doc));
    localStorage.setItem(TPL_KEY, JSON.stringify(ref));
  } catch { /* storage full or private mode */ }
}

function restore(): { doc: LabelDocument; ref: TemplateRef | null } {
  try {
    const d = localStorage.getItem(DOC_KEY);
    const r = localStorage.getItem(TPL_KEY);
    if (d) return { doc: JSON.parse(d), ref: r ? JSON.parse(r) : null };
  } catch { /* ignore */ }
  return { doc: emptyDoc(), ref: null };
}

const initial = restore();

export const useEditor = create<EditorState>((set, get) => ({
  doc: initial.doc,
  selection: [],
  past: [],
  future: [],
  templateRef: initial.ref,
  dirty: false,
  zoom: null,
  showGrid: false,
  snap: true,
  lastKey: null,
  lastAt: 0,

  load: (doc, ref = null) => {
    set((s) => ({ doc, templateRef: ref, selection: [], past: [...s.past, s.doc].slice(-HISTORY_LIMIT), future: [], dirty: false }));
    persist(doc, ref);
  },

  setDoc: (fn, coalesceKey) => {
    const s = get();
    const next = fn(s.doc);
    if (next === s.doc) return;
    const now = Date.now();
    const coalesce = coalesceKey && coalesceKey === s.lastKey && now - s.lastAt < 800;
    set({
      doc: next,
      past: coalesce ? s.past : [...s.past, s.doc].slice(-HISTORY_LIMIT),
      future: [],
      dirty: true,
      lastKey: coalesceKey ?? null,
      lastAt: now,
    });
    persist(next, s.templateRef);
  },

  begin: () => set((s) => ({ past: [...s.past, s.doc].slice(-HISTORY_LIMIT), future: [], lastKey: null })),

  live: (fn) => {
    const next = fn(get().doc);
    set({ doc: next, dirty: true });
    persist(next, get().templateRef);
  },

  updateEl: (id, patch, coalesceKey) =>
    get().setDoc((d) => ({
      ...d,
      elements: d.elements.map((e) => (e.id === id ? ({ ...e, ...patch } as Element) : e)),
    }), coalesceKey ? `${id}:${coalesceKey}` : undefined),

  add: (el) => {
    get().setDoc((d) => ({ ...d, elements: [...d.elements, el] }));
    set({ selection: [el.id] });
  },

  remove: (ids) => {
    if (!ids.length) return;
    get().setDoc((d) => ({ ...d, elements: d.elements.filter((e) => !ids.includes(e.id) || e.locked) }));
    set({ selection: [] });
  },

  duplicate: (ids) => {
    const copies = get().doc.elements.filter((e) => ids.includes(e.id)).map((e) => offsetCopy(e, 2));
    if (!copies.length) return;
    get().setDoc((d) => ({ ...d, elements: [...d.elements, ...copies] }));
    set({ selection: copies.map((c) => c.id) });
  },

  paste: (els) => {
    const copies = els.map((e) => offsetCopy(e, 1.5));
    get().setDoc((d) => ({ ...d, elements: [...d.elements, ...copies] }));
    set({ selection: copies.map((c) => c.id) });
  },

  order: (id, dir) =>
    get().setDoc((d) => {
      const els = [...d.elements];
      const i = els.findIndex((e) => e.id === id);
      if (i < 0) return d;
      const [el] = els.splice(i, 1);
      const j = dir === "top" ? els.length : dir === "bottom" ? 0 : dir === "up" ? Math.min(els.length, i + 1) : Math.max(0, i - 1);
      els.splice(j, 0, el);
      return { ...d, elements: els };
    }),

  select: (ids) => set({ selection: ids }),

  undo: () => {
    const s = get();
    const prev = s.past[s.past.length - 1];
    if (!prev) return;
    set({ doc: prev, past: s.past.slice(0, -1), future: [s.doc, ...s.future], lastKey: null, dirty: true,
          selection: s.selection.filter((id) => prev.elements.some((e) => e.id === id)) });
    persist(prev, s.templateRef);
  },

  redo: () => {
    const s = get();
    const next = s.future[0];
    if (!next) return;
    set({ doc: next, past: [...s.past, s.doc], future: s.future.slice(1), lastKey: null, dirty: true });
    persist(next, s.templateRef);
  },

  setZoom: (z) => set({ zoom: z }),
  toggle: (k) => set((s) => ({ [k]: !s[k] }) as Partial<EditorState>),
  markSaved: (ref) => {
    set({ templateRef: ref, dirty: false });
    persist(get().doc, ref);
  },
}));

function offsetCopy(e: Element, d: number): Element {
  const id = "e" + uid().slice(0, 10);
  if (e.type === "line") return { ...e, id, x: e.x + d, y: e.y, x2: e.x2 + d, y2: e.y2, locked: false };
  return { ...e, id, x: e.x + d, locked: false };
}

// --------------------------------------------------------------------------- element factory

export function newElement(type: ElementType, doc: LabelDocument, extra: Partial<Element> = {}): Element {
  const tape = tapeOf(doc.tape);
  const top = tape?.offset_mm ?? 0.7;
  const band = tape?.print_mm ?? 10.5;
  const right = Math.max(doc.margin_mm, ...doc.elements.map((e) => (e.type === "line" ? Math.max(e.x, e.x2) : e.x + e.w)));
  const x = doc.elements.length ? right + 1.5 : doc.margin_mm + 0.5;
  const id = "e" + uid().slice(0, 10);
  const h = Math.min(band * 0.8, 20);
  const y = top + (band - h) / 2;
  const base = { id, x, y, rotation: 0, color: "ink" as const };
  switch (type) {
    case "text":
      return { ...base, type, w: Math.max(20, h * 3), h, text: "Text", font: "Inter", weight: 600, italic: false,
               size_pt: Math.max(6, Math.round(h * 1.6)), align: "left", valign: "middle", line_height: 1.15,
               letter_spacing: 0, fit: "shrink", uppercase: false, ...extra } as Element;
    case "rect":
      return { ...base, type, w: h * 2, h, stroke_mm: 0.3, fill: false, radius_mm: 1, style: "solid", ...extra } as Element;
    case "ellipse":
      return { ...base, type, w: h, h, stroke_mm: 0.3, fill: false, ...extra } as Element;
    case "line":
      return { id, type, x, y: top + band / 2, x2: x + 15, y2: top + band / 2, stroke_mm: 0.3, style: "solid",
               color: "ink", ...extra } as Element;
    case "qr":
      return { ...base, type, w: h, h, data: "https://", ecc: "M", ...extra } as Element;
    case "barcode":
      return { ...base, type, w: Math.max(25, h * 3), h, data: "12345678", symbology: "code128", show_text: true, ...extra } as Element;
    case "icon":
      return { ...base, type, w: h, h, icon: "star", filled: false, weight: 400, ...extra } as Element;
    case "image":
      return { ...base, type, w: h, h, asset_id: "", mode: "threshold", threshold: 128, invert: false, fit: "contain", ...extra } as Element;
  }
}

export const elementLabel: Record<ElementType, string> = {
  text: "Text", rect: "Rechteck", ellipse: "Ellipse", line: "Linie", qr: "QR-Code", barcode: "Barcode",
  image: "Grafik", icon: "Symbol",
};

export function bbox(e: Element) {
  if (e.type === "line") {
    return { x: Math.min(e.x, e.x2), y: Math.min(e.y, e.y2), w: Math.abs(e.x2 - e.x), h: Math.abs(e.y2 - e.y) };
  }
  return { x: e.x, y: e.y, w: e.w, h: e.h };
}

export function contentRight(doc: LabelDocument) {
  return doc.elements.filter((e) => !e.hidden).reduce((m, e) => Math.max(m, bbox(e).x + bbox(e).w), 0);
}

export function autoLength(doc: LabelDocument) {
  if (doc.length_mm) return doc.length_mm;
  return Math.max(2 * doc.margin_mm + 4.03, contentRight(doc) + doc.margin_mm);
}

export function placeholdersOf(doc: LabelDocument): string[] {
  const out: string[] = [];
  const re = /\{\{\s*([\w.\- äöüÄÖÜß]+?)\s*\}\}/g;
  for (const e of doc.elements) {
    const s = (e as { text?: string; data?: string }).text ?? (e as { data?: string }).data ?? "";
    for (const m of s.matchAll(re)) if (!out.includes(m[1])) out.push(m[1]);
  }
  return out;
}

export const BUILTIN_VARS = ["datum", "date", "uhrzeit", "jahr", "monat"];
