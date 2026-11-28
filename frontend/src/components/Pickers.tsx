import { useEffect, useRef, useState } from "react";
import { ImagePlus, Search, X } from "lucide-react";
import { api } from "../lib/api";
import type { Asset } from "../lib/types";

export const ICON_SUGGESTIONS = [
  "router", "wifi", "lan", "dns", "storage", "memory", "devices", "smartphone", "computer", "tv", "speaker",
  "home_iot_device", "lightbulb", "power", "bolt", "electrical_services", "outlet", "power_settings_new",
  "thermostat", "sensors", "videocam", "lock", "key", "home", "garage", "meeting_room", "bed", "bathtub",
  "kitchen", "coffee", "restaurant", "grocery", "egg", "local_pizza", "nutrition", "spa", "eco", "potted_plant",
  "yard", "water_drop", "local_florist", "grass", "sunny", "ac_unit", "local_fire_department", "build",
  "handyman", "hardware", "construction", "carpenter", "plumbing", "settings", "inventory_2", "package_2",
  "folder", "description", "receipt_long", "savings", "euro", "event", "schedule", "star", "favorite",
  "warning", "error", "info", "check_circle", "cancel", "arrow_forward", "arrow_upward", "recycling",
  "delete", "pets", "child_care", "medication", "medical_services", "cable", "usb", "settings_ethernet",
  "qr_code_2", "barcode", "label", "bookmark", "flag", "place", "location_on", "public", "mail", "call",
];

export function IconPicker({ value, onPick, onClose }: { value: string; onPick: (n: string) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [names, setNames] = useState<string[]>(ICON_SUGGESTIONS);
  useEffect(() => {
    if (!q.trim()) { setNames(ICON_SUGGESTIONS); return; }
    const t = setTimeout(() => api.icons(q).then((r) => setNames(r.map((x) => x.name))).catch(() => {}), 180);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="popover icon-picker" role="dialog" aria-label="Symbol wählen">
      <div className="popover-head">
        <div className="search">
          <Search size={15} />
          <input autoFocus placeholder="Symbol suchen (englisch, z. B. router, plant)" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Schließen"><X size={16} /></button>
      </div>
      <div className="icon-grid">
        {names.map((n) => (
          <button key={n} title={n} className={n === value ? "active" : ""} onClick={() => onPick(n)}>
            <img src={api.iconUrl(n, 48)} alt={n} loading="lazy" width={24} height={24} />
          </button>
        ))}
        {!names.length && <p className="muted">Keine Treffer</p>}
      </div>
      <p className="muted small">Material Symbols (Apache 2.0) · über 3.000 Symbole durchsuchbar</p>
    </div>
  );
}

async function rasterizeSvg(file: File): Promise<Blob> {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const scale = 1600 / Math.max(img.naturalWidth || 400, img.naturalHeight || 400);
    const c = document.createElement("canvas");
    c.width = Math.round((img.naturalWidth || 400) * scale);
    c.height = Math.round((img.naturalHeight || 400) * scale);
    c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
    return await new Promise((res) => c.toBlob((b) => res(b!), "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function AssetPicker({ value, onPick }: { value: string; onPick: (a: Asset) => void }) {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { api.assets().then(setAssets).catch(() => {}); }, []);

  const upload = async (file: File) => {
    setBusy(true);
    setErr(null);
    try {
      const blob = file.type === "image/svg+xml" ? await rasterizeSvg(file) : file;
      const a = await api.uploadAsset(blob, file.name.replace(/\.svg$/i, ".png"));
      setAssets((x) => [a, ...x]);
      onPick(a);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="asset-picker">
      <div className="asset-grid">
        <button className="asset-add" onClick={() => input.current?.click()} disabled={busy}>
          <ImagePlus size={18} /><span>{busy ? "Lädt…" : "Hochladen"}</span>
        </button>
        {assets.map((a) => (
          <button key={a.id} className={a.id === value ? "active" : ""} title={a.filename} onClick={() => onPick(a)}>
            <img src={api.assetUrl(a.id)} alt={a.filename} loading="lazy" />
          </button>
        ))}
      </div>
      <input ref={input} type="file" hidden accept="image/png,image/jpeg,image/webp,image/gif,image/svg+xml"
             onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }} />
      {err && <p className="error small">{err}</p>}
      <p className="muted small">PNG, JPG, WebP, GIF oder SVG. Logos werden in Schwarzweiß umgesetzt.</p>
    </div>
  );
}
