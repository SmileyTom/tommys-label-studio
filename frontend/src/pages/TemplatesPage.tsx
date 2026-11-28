import { useEffect, useMemo, useState } from "react";
import { Copy, MoreHorizontal, Pencil, Printer, RotateCcw, Search, Star, Trash2 } from "lucide-react";
import Thumb from "../components/Thumb";
import { api } from "../lib/api";
import { tapeOf, useEditor } from "../lib/store";
import type { Template } from "../lib/types";

export default function TemplatesPage({ onOpen, onBatch, onToast }: {
  onOpen: () => void; onBatch: (t: Template) => void; onToast: (m: string) => void;
}) {
  const [items, setItems] = useState<Template[]>([]);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<string>("Alle");
  const [menu, setMenu] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const { load, dirty } = useEditor();

  const refresh = () => api.templates().then(setItems).finally(() => setLoading(false));
  useEffect(() => { refresh(); }, []);

  const categories = useMemo(() => ["Alle", "Favoriten", ...Array.from(new Set(items.map((t) => t.category)))], [items]);
  const shown = items.filter((t) =>
    (cat === "Alle" || (cat === "Favoriten" ? t.favorite : t.category === cat)) &&
    (!q || `${t.name} ${t.category} ${t.description}`.toLowerCase().includes(q.toLowerCase())));

  const open = (t: Template) => {
    if (dirty && !confirm("Ungespeicherte Änderungen im Editor verwerfen?")) return;
    load(t.document, { id: t.id, name: t.name, category: t.category, builtin: !!t.builtin });
    onOpen();
  };
  const act = async (fn: () => Promise<unknown>, msg: string) => {
    setMenu(null);
    try { await fn(); onToast(msg); refresh(); } catch (e) { onToast((e as Error).message); }
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Vorlagen</h1>
          <p className="muted">{items.length} Vorlagen · alle bearbeitbar, duplizierbar und mit Platzhaltern für Seriendruck & API</p>
        </div>
        <div className="search big">
          <Search size={16} />
          <input placeholder="Vorlagen durchsuchen" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </header>
      <div className="chips-row">
        {categories.map((c) => (
          <button key={c} className={`chip ${c === cat ? "active" : ""}`} onClick={() => setCat(c)}>{c}</button>
        ))}
      </div>
      {loading && <p className="muted">Lade…</p>}
      <div className="template-grid">
        {shown.map((t) => (
          <article key={t.id} className="template-card">
            <button className="template-preview" onClick={() => open(t)} title="Im Editor öffnen">
              <Thumb doc={t.document} />
            </button>
            <div className="template-meta">
              <div className="template-title">
                <h3>{t.name}</h3>
                <button className={`icon-btn fav ${t.favorite ? "active" : ""}`} title="Favorit"
                        onClick={() => act(() => api.updateTemplate(t.id, { ...t, favorite: !t.favorite }), t.favorite ? "Aus Favoriten entfernt" : "Zu Favoriten hinzugefügt")}>
                  <Star size={15} fill={t.favorite ? "currentColor" : "none"} />
                </button>
                <div className="menu-wrap">
                  <button className="icon-btn" onClick={() => setMenu(menu === t.id ? null : t.id)} aria-label="Mehr"><MoreHorizontal size={16} /></button>
                  {menu === t.id && (
                    <div className="menu right" onMouseLeave={() => setMenu(null)}>
                      <button onClick={() => open(t)}><Pencil size={15} /> Bearbeiten</button>
                      <button onClick={() => { setMenu(null); onBatch(t); }}><Printer size={15} /> Seriendruck</button>
                      <button onClick={() => act(() => api.duplicateTemplate(t.id), "Vorlage dupliziert")}><Copy size={15} /> Duplizieren</button>
                      <button className="danger" onClick={() => confirm(`„${t.name}“ löschen?`) && act(() => api.deleteTemplate(t.id), "Vorlage gelöscht")}>
                        <Trash2 size={15} /> Löschen</button>
                    </div>
                  )}
                </div>
              </div>
              <p className="muted small">{t.description}</p>
              <div className="badges">
                <span className="badge">{tapeOf(t.document.tape)?.label ?? t.document.tape}</span>
                <span className="badge subtle">{t.category}</span>
                {!t.builtin && <span className="badge accent">Eigene</span>}
              </div>
            </div>
          </article>
        ))}
      </div>
      {!loading && !shown.length && <p className="muted">Keine Vorlagen gefunden.</p>}
      <footer className="page-foot">
        <button className="btn subtle" onClick={() => act(() => api.restoreTemplates(), "Standardvorlagen wiederhergestellt")}>
          <RotateCcw size={15} /> Gelöschte Standardvorlagen wiederherstellen</button>
      </footer>
    </div>
  );
}
