import { useCallback, useEffect, useState } from "react";
import { House, LayoutTemplate, PenTool, Printer, Rows3 } from "lucide-react";
import EditorPage from "./pages/EditorPage";
import TemplatesPage from "./pages/TemplatesPage";
import BatchPage from "./pages/BatchPage";
import PrinterPage from "./pages/PrinterPage";
import DevicesPage from "./pages/DevicesPage";
import { api } from "./lib/api";
import { tapeOf, useEditor, useMeta } from "./lib/store";
import type { Template } from "./lib/types";

type Route = "editor" | "vorlagen" | "serie" | "geraete" | "drucker";
const ROUTES: { id: Route; label: string; icon: React.ReactNode }[] = [
  { id: "editor", label: "Editor", icon: <PenTool size={19} /> },
  { id: "vorlagen", label: "Vorlagen", icon: <LayoutTemplate size={19} /> },
  { id: "serie", label: "Seriendruck", icon: <Rows3 size={19} /> },
  { id: "geraete", label: "Geräte", icon: <House size={19} /> },
  { id: "drucker", label: "Drucker", icon: <Printer size={19} /> },
];

const current = (): Route => {
  const h = location.hash.replace(/^#\/?/, "").split("?")[0] as Route;
  return ROUTES.some((r) => r.id === h) ? h : "editor";
};
const NAME_KEY = "labelstudio.appName";

/** Instance name from the server config (LS_APP_NAME); cached to avoid a flash of the default name. */
function useAppName() {
  const [name, setName] = useState(() => localStorage.getItem(NAME_KEY) || "Label Studio");
  useEffect(() => {
    api.app().then((a) => { setName(a.name); localStorage.setItem(NAME_KEY, a.name); }).catch(() => {});
  }, []);
  useEffect(() => {
    document.title = name;
    document.querySelector('meta[name="apple-mobile-web-app-title"]')?.setAttribute("content", name);
  }, [name]);
  return name;
}

const hashParam = (k: string) => new URLSearchParams(location.hash.split("?")[1] ?? "").get(k);

export default function App() {
  const [route, setRoute] = useState<Route>(current);
  const appName = useAppName();
  const [toast, setToast] = useState<string | null>(null);
  const [batchTemplate, setBatchTemplate] = useState<Template | null>(null);
  const { status, statusError, setMeta } = useMeta();

  useEffect(() => {
    const on = () => setRoute(current());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const go = (r: Route) => { location.hash = `/${r}`; };

  const showToast = useCallback((m: string) => {
    setToast(m);
    window.clearTimeout((showToast as unknown as { t?: number }).t);
    (showToast as unknown as { t?: number }).t = window.setTimeout(() => setToast(null), 2800);
  }, []);

  // deep links: #/editor?vorlage=<id> opens a template, #/serie?vorlage=<id> preselects it for batch printing
  useEffect(() => {
    const open = () => {
      const id = hashParam("vorlage");
      if (!id) return;
      api.template(id).then((t) => {
        if (current() === "serie") setBatchTemplate(t);
        else useEditor.getState().load(t.document, { id: t.id, name: t.name, category: t.category, builtin: !!t.builtin });
        history.replaceState(null, "", `#/${current()}`);
      }).catch(() => showToast(`Vorlage „${id}“ nicht gefunden`));
    };
    open();
    window.addEventListener("hashchange", open);
    return () => window.removeEventListener("hashchange", open);
  }, [showToast]);

  // static metadata + font faces for the font picker
  useEffect(() => {
    api.tapes().then((tapes) => setMeta({ tapes })).catch(() => {});
    api.fonts().then((fonts) => {
      setMeta({ fonts });
      const css = fonts.flatMap((f) => [
        `@font-face{font-family:'${f.name}';src:url(${api.fontUrl(f.file)}) format('truetype');font-weight:${f.weights[0]} ${f.weights[1]};font-display:swap}`,
        f.italic_file ? `@font-face{font-family:'${f.name}';font-style:italic;src:url(${api.fontUrl(f.italic_file)}) format('truetype');font-weight:${f.weights[0]} ${f.weights[1]};font-display:swap}` : "",
      ]).join("\n");
      const el = document.createElement("style");
      el.textContent = css;
      document.head.appendChild(el);
    }).catch(() => {});
  }, [setMeta]);

  // printer status polling (slower when the tab is hidden)
  useEffect(() => {
    let alive = true;
    let timer: number;
    const tick = async () => {
      try {
        const s = await api.status();
        if (alive) setMeta({ status: s, statusError: null });
      } catch (e) {
        if (alive) setMeta({ statusError: (e as Error).message });
      }
      if (alive) timer = window.setTimeout(tick, document.hidden ? 20000 : 5000);
    };
    tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [setMeta]);

  const r = status?.raster;
  const state = statusError ? "bad" : !status ? "unknown" : !status.online ? "bad" : r?.errors.length ? "bad" : status.busy ? "accent" : "ok";
  const stateText = statusError ? "Server offline" : !status ? "Prüfe…" : !status.online ? "Drucker offline"
    : r?.errors.length ? r.errors[0].message : status.busy ? "Druckt…" : "Bereit";

  return (
    <div className="app">
      <nav className="sidebar">
        <div className="brand">
          <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden><rect x="2" y="9" width="28" height="14" rx="3.5" fill="var(--accent)" />
            <rect x="6" y="13" width="14" height="2.6" rx="1.3" fill="#fff" /><rect x="6" y="17" width="9" height="2" rx="1" fill="#fff" opacity=".7" /></svg>
          <span>{appName}</span>
        </div>
        {ROUTES.map((x) => (
          <a key={x.id} href={`#/${x.id}`} className={`nav-item ${route === x.id ? "active" : ""}`} onClick={() => go(x.id)}>
            {x.icon}<span>{x.label}</span>
          </a>
        ))}
        <button className="printer-pill" onClick={() => go("drucker")} title={status?.message ?? ""}>
          <span className={`dot ${state}`} />
          <span className="pill-text">
            <strong>{stateText}</strong>
            <small>{status?.tape_key ? `${tapeOf(status.tape_key)?.label} · ${r?.media_type ?? ""}` : status?.online ? "Band unbekannt" : status?.host ?? ""}</small>
          </span>
        </button>
      </nav>

      <main className="main">
        {route === "editor" && <EditorPage onToast={showToast} />}
        {route === "vorlagen" && <TemplatesPage onOpen={() => go("editor")} onToast={showToast}
                                                onBatch={(t) => { setBatchTemplate(t); go("serie"); }} />}
        {route === "serie" && <BatchPage initialTemplate={batchTemplate} />}
        {route === "geraete" && <DevicesPage onOpenEditor={() => go("editor")} />}
        {route === "drucker" && <PrinterPage onOpenEditor={() => go("editor")} onToast={showToast} />}
      </main>
      <datalist id="categories">
        {["Küche & Vorratsgläser", "Gewürze", "Garten & Pflanzen", "Werkstatt", "Werkzeug", "Elektrik", "Sicherungskasten",
          "Netzwerk & IT", "Smart Home", "Kabelbeschriftungen", "Ordner & Dokumente", "Haushalt", "Inventarisierung",
          "QR-Code-Etiketten", "Eigene"].map((c) => <option key={c} value={c} />)}
      </datalist>
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  );
}
