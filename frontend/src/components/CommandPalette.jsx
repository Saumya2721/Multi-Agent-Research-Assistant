import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Bell,
  Brain,
  FileText,
  LayoutDashboard,
  Library,
  Radar,
  Search,
} from "lucide-react";

const NAV_COMMANDS = [
  { id: "nav-dashboard", type: "view", target: "dashboard", label: "Go to Dashboard", hint: "Browse & start research", icon: LayoutDashboard },
  { id: "nav-objectives", type: "view", target: "objectives", label: "Go to Objectives", hint: "Scheduled monitoring", icon: Radar },
  { id: "nav-findings", type: "view", target: "findings", label: "Go to Findings", hint: "Cross-run reusable claims", icon: Library },
  { id: "nav-updates", type: "view", target: "updates", label: "Go to Updates", hint: "Change-detection feed", icon: Bell },
  { id: "nav-memories", type: "view", target: "memories", label: "Go to Memories", hint: "Long-term preferences & facts", icon: Brain },
];

export default function CommandPalette({ open, onClose, runs = [], onNavigate, onOpenRun }) {
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef(null);

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matchedNav = NAV_COMMANDS.filter(
      (cmd) => !q || cmd.label.toLowerCase().includes(q) || cmd.hint.toLowerCase().includes(q)
    );
    const matchedRuns = runs
      .filter((r) => !q || String(r.topic || "").toLowerCase().includes(q))
      .slice(0, 6)
      .map((r) => ({
        id: `run-${r.id}`,
        type: "run",
        target: r.id,
        label: r.topic,
        hint: `${r.status} · ${r.paper_count || 0} papers`,
        icon: FileText,
      }));
    return [...matchedNav, ...matchedRuns];
  }, [query, runs]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setCursor(0);
      window.setTimeout(() => inputRef.current?.focus(), 10);
    }
  }, [open]);

  useEffect(() => {
    if (cursor >= items.length) setCursor(0);
  }, [items.length, cursor]);

  if (!open) return null;

  function selectItem(item) {
    if (!item) return;
    if (item.type === "view") onNavigate(item.target);
    else onOpenRun(item.target);
    onClose();
  }

  function handleKeyDown(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setCursor((c) => (items.length ? (c + 1) % items.length : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setCursor((c) => (items.length ? (c - 1 + items.length) % items.length : 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      selectItem(items[cursor]);
    }
  }

  return (
    <div
      className="cmd-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Quick command palette"
      onClick={onClose}
    >
      <div className="cmd-panel" onClick={(e) => e.stopPropagation()} onKeyDown={handleKeyDown}>
        <div className="cmd-input-row">
          <Search size={16} aria-hidden="true" style={{ color: "var(--muted)", flexShrink: 0 }} />
          <input
            ref={inputRef}
            className="cmd-input"
            placeholder="Jump to a page or search research runs..."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setCursor(0);
            }}
          />
          <kbd className="kbd-chip">Esc</kbd>
        </div>
        <div className="cmd-list" role="listbox">
          {items.length === 0 ? (
            <div className="cmd-empty">No matching views or research runs.</div>
          ) : (
            items.map((item, idx) => {
              const Icon = item.icon;
              const isSelected = idx === cursor;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`cmd-item ${isSelected ? "selected" : ""}`}
                  onMouseEnter={() => setCursor(idx)}
                  onClick={() => selectItem(item)}
                >
                  <Icon size={15} aria-hidden="true" style={{ color: isSelected ? "var(--accent)" : "var(--muted)", flexShrink: 0 }} />
                  <span className="cmd-item-label">{item.label}</span>
                  <span className="cmd-item-hint">{item.hint}</span>
                  {isSelected && <ArrowRight size={13} aria-hidden="true" style={{ color: "var(--accent)" }} />}
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
