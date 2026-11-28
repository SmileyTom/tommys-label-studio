import { useEffect, useRef, useState } from "react";
import { Loader2, Pencil, Printer, RotateCcw, Sparkles, X } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { autoLength, useEditor, useMeta } from "../lib/store";
import type { LabelDocument } from "../lib/types";
import PrintDialog from "./PrintDialog";
import Thumb from "./Thumb";

const EXAMPLES = [
  "Erstelle ein elegantes Etikett für ein Vorratsglas mit getrocknetem Basilikum.",
  "Erstelle ein technisches Etikett für meinen UniFi Access Point im Wohnzimmer inklusive QR-Code.",
  "Erstelle zehn einheitliche Etiketten für meine Gewürzgläser im minimalistischen Stil.",
  "Kabelfahne für das HDMI-Kabel vom Fernseher zum AV-Receiver.",
  "Ordnerrücken „Steuern 2026“ im klaren, modernen Stil.",
];

interface Result {
  name: string;
  document: LabelDocument;
  rows: Record<string, string>[];
  warnings: string[];
  fixes: string[];
  attempts: number;
}

export default function AiDialog({ onClose }: { onClose: () => void }) {
  const { tapes, status } = useMeta();
  const editorTape = useEditor((s) => s.doc.tape);
  const load = useEditor((s) => s.load);
  const [available, setAvailable] = useState<{ ok: boolean; msg?: string } | null>(null);
  const [prompt, setPrompt] = useState("");
  const [tape, setTape] = useState(status?.tape_key ?? editorTape);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [printing, setPrinting] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    api.aiStatus().then((s) => setAvailable({ ok: s.available, msg: s.message })).catch((e) => setAvailable({ ok: false, msg: e.message }));
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const generate = async () => {
    if (prompt.trim().length < 3) return;
    setBusy(true); setError(null); setResult(null); setElapsed(0);
    const t0 = Date.now();
    timer.current = window.setInterval(() => setElapsed(Math.round((Date.now() - t0) / 1000)), 500);
    try {
      setResult(await api.aiGenerate(prompt, tape));
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      window.clearInterval(timer.current);
      setBusy(false);
    }
  };

  const openInEditor = () => {
    if (!result) return;
    const vars = { ...result.document.variables, ...(result.rows[0] ?? {}) };
    load({ ...result.document, variables: vars }, null);
    onClose();
  };

  const previews = result ? (result.rows.length ? result.rows.slice(0, 6) : [{}]) : [];

  return (
    <div className="modal-backdrop" onPointerDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label="Etikett mit KI erstellen">
        <header className="modal-head">
          <h2><Sparkles size={18} /> Etikett mit KI erstellen</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Schließen"><X size={18} /></button>
        </header>

        {available && !available.ok && <p className="notice warn">{available.msg}</p>}

        <textarea className="text-input ai-prompt" rows={3} autoFocus value={prompt} disabled={busy}
                  placeholder="Beschreibe das Etikett – Inhalt, Zweck, Stil, Anzahl …"
                  onChange={(e) => setPrompt(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) generate(); }} />
        <div className="ai-examples">
          {EXAMPLES.map((x) => <button key={x} className="chip" disabled={busy} onClick={() => setPrompt(x)}>{x.replace(/^Erstelle /, "").slice(0, 48)}…</button>)}
        </div>
        <div className="row-actions">
          <label className="field"><span className="field-label">Band</span>
            <select value={tape} onChange={(e) => setTape(e.target.value)} disabled={busy}>
              {tapes.filter((t) => t.family === "tze").map((t) => (
                <option key={t.key} value={t.key}>{t.label}{t.key === status?.tape_key ? " (eingelegt)" : ""}</option>))}
            </select>
          </label>
          <button className="btn primary ai-go" disabled={busy || prompt.trim().length < 3 || available?.ok === false} onClick={generate}>
            {busy ? <><Loader2 size={16} className="spin" /> Gestaltet … {elapsed}s</> : <><Sparkles size={16} /> {result ? "Neu erzeugen" : "Erzeugen"}</>}
          </button>
        </div>
        {busy && <p className="muted small">Die KI entwirft, Label Studio prüft und korrigiert das Ergebnis – das dauert meist 5–30 Sekunden.</p>}
        {error && <p className="notice error">{error}</p>}

        {result && (
          <div className="ai-result">
            <div className="ai-result-head">
              <strong>{result.name}</strong>
              <span className="muted small">
                {result.rows.length > 1 ? `${result.rows.length} Etiketten · ` : ""}{result.document.elements.length} Elemente
                {result.attempts > 1 ? ` · ${result.attempts} Entwürfe` : ""}
              </span>
            </div>
            <div className="ai-previews">
              {previews.map((row, i) => <Thumb key={i} doc={result.document} variables={row} />)}
              {result.rows.length > previews.length && <p className="muted small">+ {result.rows.length - previews.length} weitere</p>}
            </div>
            {result.warnings.length > 0 && (
              <p className="notice warn small">Bitte im Editor prüfen: {result.warnings.slice(0, 2).join(" · ")}</p>)}
            {result.fixes.length > 0 && <p className="muted small">Automatisch angepasst: {[...new Set(result.fixes)].join(", ")}</p>}
            <p className="muted small">Alle Elemente sind normal bearbeitbar. Platzhalter wie {"{{ip}}"} werden im Seriendruck oder auf der Seite „Geräte“ automatisch befüllt.</p>
            <footer className="modal-foot">
              <button className="btn" onClick={() => { setResult(null); }}><RotateCcw size={15} /> Verwerfen</button>
              <button className="btn" onClick={openInEditor}><Pencil size={15} /> Im Editor öffnen</button>
              {result.rows.length > 1 && (
                <button className="btn primary" onClick={() => setPrinting(true)}><Printer size={15} /> Alle {result.rows.length} drucken</button>)}
            </footer>
          </div>
        )}
      </div>
      {printing && result && (
        <PrintDialog document={result.document} rows={result.rows} title={`KI: ${result.name}`} source="ai"
                     labelLengthMm={autoLength(result.document)} onClose={() => setPrinting(false)} />
      )}
    </div>
  );
}
