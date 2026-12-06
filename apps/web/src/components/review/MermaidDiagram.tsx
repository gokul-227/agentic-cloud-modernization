"use client";

import { useEffect, useId, useState } from "react";

/** Renders a Mermaid definition client-side. mermaid is loaded lazily so the static export and
 * first paint do not carry it; definitions come from the API's rule-based generator. */
export function MermaidDiagram({ chart, label }: { chart: string; label: string }) {
  const id = "m" + useId().replace(/[^a-zA-Z0-9]/g, "");
  const [svg, setSvg] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const mermaid = (await import("mermaid")).default;
        mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral" });
        const out = await mermaid.render(id, chart);
        if (!cancelled) {
          setSvg(out.svg);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "diagram could not be rendered");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [chart, id]);

  if (error)
    return (
      <div>
        <p className="mb-2 text-xs text-amber-600">Diagram could not be rendered ({error}). Mermaid source:</p>
        <pre className="overflow-x-auto rounded bg-slate-50 p-2 text-xs dark:bg-slate-900">{chart}</pre>
      </div>
    );
  return (
    <div
      role="img"
      aria-label={label}
      className="overflow-x-auto rounded-md border border-slate-200 bg-white p-2 dark:border-slate-800"
      // SVG produced by mermaid with securityLevel "strict" (labels sanitised; no scripts or click handlers).
      dangerouslySetInnerHTML={{ __html: svg || "" }}
    />
  );
}
