import { useEffect, useMemo, useRef, useState } from "react";
import { ClipboardPaste, FileSpreadsheet, Printer, Upload } from "lucide-react";
import PrintDialog from "../components/PrintDialog";
import Thumb from "../components/Thumb";
import { api } from "../lib/api";
import { BUILTIN_VARS, autoLength, placeholdersOf, useEditor } from "../lib/store";
import type { LabelDocument, Template } from "../lib/types";

type Source = { kind: "editor" } | { kind: "template"; template: Template };

function parseTable(text: string): { columns: string[]; rows: Record<string, string>[] } {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return { columns: [], rows: [] };
  const first = lines[0];
  const delim = ["\t", ";", ","].map((d) => [d, first.split(d).length] as const).sort((a, b) => b[1] - a[1])[0][0];
  const split = (l: string) => l.split(delim).map((c) => c.trim().replace(/^"(.*)"$/, "$1"));
  const columns = split(first);
  return { columns, rows: lines.slice(1).map((l) => Object.fromEntries(split(l).map((v, i) => [columns[i] ?? `Spalte${i + 1}`, v]))) };
}

export default function BatchPage({ initialTemplate }: { initialTemplate?: Template | null }) {
  const editorDoc = useEditor((s) => s.doc);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [source, setSource] = useState<Source>(initialTemplate ? { kind: "template", template: initialTemplate } : { kind: "editor" });
  const [columns, setColumns] = useState<string[]>([]);
  const [rows, setRows] = useState<Record<string, string>[]>([]);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [paste, setPaste] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => { api.templates().then(setTemplates).catch(() => {}); }, []);
  useEffect(() => { if (initialTemplate) setSource({ kind: "template", template: initialTemplate }); }, [initialTemplate]);

  const doc: LabelDocument = source.kind === "editor" ? editorDoc : source.template.document;
  const placeholders = placeholdersOf(doc).filter((p) => !BUILTIN_VARS.includes(p));

  // auto-map placeholders to columns with the same (case-insensitive) name
  useEffect(() => {
    setMapping((m) => {
      const out: Record<string, string> = {};
      for (const p of placeholders) {
        out[p] = m[p] && columns.includes(m[p]) ? m[p] : columns.find((c) => c.toLowerCase() === p.toLowerCase()) ?? "";
      }
      return out;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [columns.join("|"), placeholders.join("|")]);

  const setData = (c: string[], r: Record<string, string>[]) => {
    setColumns(c);
    setRows(r);
    setSelected(new Set(r.map((_, i) => i)));
  };

  const upload = async (f: File) => {
    setErr(null);
    try { const r = await api.parseCsv(f); setData(r.columns, r.rows); } catch (e) { setErr((e as Error).message); }
  };

  const labelRows = useMemo(() => rows.map((r, i) => ({ i, vars: Object.fromEntries(placeholders.map((p) => [p, mapping[p] ? r[mapping[p]] ?? "" : doc.variables[p] ?? ""])) }))
    .filter((x) => selected.has(x.i)), [rows, mapping, selected, placeholders, doc.variables]);
  const unmapped = placeholders.filter((p) => !mapping[p] && !doc.variables[p]);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Seriendruck</h1>
          <p className="muted">CSV oder Tabelle einfügen, Platzhalter zuordnen, Vorschau prüfen, alles in einem Auftrag drucken.</p>
        </div>
      </header>

      <div className="batch-layout">
        <section className="card">
          <h2>1 · Etikett</h2>
          <select value={source.kind === "editor" ? "__editor" : source.template.id}
                  onChange={(e) => {
                    const t = templates.find((x) => x.id === e.target.value);
                    setSource(t ? { kind: "template", template: t } : { kind: "editor" });
                  }}>
            <option value="__editor">Aktuelles Etikett im Editor</option>
            {templates.map((t) => <option key={t.id} value={t.id}>{t.category} – {t.name}</option>)}
          </select>
          <Thumb doc={doc} />
          {placeholders.length
            ? <p className="muted small">Platzhalter: {placeholders.map((p) => <code key={p}>{`{{${p}}}`}</code>)}</p>
            : <p className="notice warn small">Dieses Etikett hat keine Platzhalter – alle Etiketten wären gleich. Im Editor Text wie {"{{name}}"} einfügen.</p>}
        </section>

        <section className="card">
          <h2>2 · Daten</h2>
          <div className="row-actions">
            <button className="btn" onClick={() => fileRef.current?.click()}><Upload size={15} /> CSV-Datei wählen</button>
            <input ref={fileRef} type="file" accept=".csv,text/csv,text/plain" hidden
                   onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }} />
          </div>
          <textarea className="paste" rows={4} value={paste} onChange={(e) => setPaste(e.target.value)}
                    placeholder={"…oder aus Excel/Numbers einfügen (erste Zeile = Spaltennamen)\nname;ip\nAP Büro;192.168.1.20"} />
          <button className="btn small" disabled={!paste.trim()} onClick={() => { const t = parseTable(paste); setData(t.columns, t.rows); }}>
            <ClipboardPaste size={14} /> Übernehmen</button>
          {err && <p className="notice error">{err}</p>}
          {columns.length > 0 && <p className="muted small"><FileSpreadsheet size={14} /> {rows.length} Zeilen · {columns.length} Spalten</p>}

          {placeholders.length > 0 && columns.length > 0 && (
            <div className="mapping">
              <h3>Zuordnung</h3>
              {placeholders.map((p) => (
                <label key={p} className="map-row">
                  <code>{`{{${p}}}`}</code>
                  <select value={mapping[p] ?? ""} onChange={(e) => setMapping((m) => ({ ...m, [p]: e.target.value }))}>
                    <option value="">{doc.variables[p] ? `Standard: ${doc.variables[p]}` : "— nicht zugeordnet —"}</option>
                    {columns.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </label>
              ))}
            </div>
          )}
        </section>
      </div>

      {rows.length > 0 && (
        <section className="card">
          <div className="card-head">
            <h2>3 · Vorschau ({labelRows.length} von {rows.length} ausgewählt)</h2>
            <div className="row-actions">
              <button className="btn small" onClick={() => setSelected(new Set(rows.map((_, i) => i)))}>Alle</button>
              <button className="btn small" onClick={() => setSelected(new Set())}>Keine</button>
              <button className="btn primary" disabled={!labelRows.length || unmapped.length > 0} onClick={() => setPrinting(true)}>
                <Printer size={16} /> {labelRows.length} Etiketten drucken</button>
            </div>
          </div>
          {unmapped.length > 0 && <p className="notice warn">Nicht zugeordnet: {unmapped.map((p) => `{{${p}}}`).join(", ")}</p>}
          <div className="batch-grid">
            {rows.map((r, i) => {
              const vars = Object.fromEntries(placeholders.map((p) => [p, mapping[p] ? r[mapping[p]] ?? "" : doc.variables[p] ?? ""]));
              return (
                <label key={i} className={`batch-item ${selected.has(i) ? "on" : ""}`}>
                  <input type="checkbox" checked={selected.has(i)}
                         onChange={(e) => setSelected((s) => { const n = new Set(s); if (e.target.checked) n.add(i); else n.delete(i); return n; })} />
                  <span className="batch-num">{i + 1}</span>
                  <Thumb doc={doc} variables={vars} />
                </label>
              );
            })}
          </div>
        </section>
      )}

      {printing && (
        <PrintDialog document={doc} rows={labelRows.map((r) => r.vars)} source="batch"
                     title={`Seriendruck: ${source.kind === "template" ? source.template.name : "Editor"}`}
                     templateId={source.kind === "template" ? source.template.id : null}
                     labelLengthMm={autoLength(doc)} onClose={() => setPrinting(false)} />
      )}
    </div>
  );
}
