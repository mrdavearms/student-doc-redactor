/** The engine's own words, there for whoever helps with the problem. */
export default function TechnicalDetail({ text }: { text?: string }) {
  if (!text) return null;
  return (
    <details className="mt-1 text-xs text-muted">
      <summary className="min-h-6 cursor-pointer">Technical detail</summary>
      <p className="break-words font-mono">{text}</p>
    </details>
  );
}
