import { useState, useEffect, useCallback, useRef, useId } from 'react';
import { ChevronDown, ChevronUp, ChevronLeft, ChevronRight, Eye } from 'lucide-react';
import { api } from '../api';
import { Button, Card, LiveRegion, cn } from './ui';

interface PreviewSectionProps {
  /** Array of { originalPath, redactedPath, filename } */
  documents: { originalPath: string; redactedPath: string; filename: string }[];
}

export default function PreviewSection({ documents }: PreviewSectionProps) {
  const [expanded, setExpanded] = useState(true);
  const [docIndex, setDocIndex] = useState(0);
  const [pageNum, setPageNum] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  // Page images hold the document itself: component state only (rule 24).
  const [originalImg, setOriginalImg] = useState<string | null>(null);
  const [redactedImg, setRedactedImg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // A slow earlier page must not land under a later document's name.
  const latest = useRef(0);
  const panelId = useId();

  const loadPage = useCallback(async (dIdx: number, pNum: number) => {
    const d = documents[dIdx];
    if (!d) return;
    const mine = ++latest.current;
    setLoading(true);
    setOriginalImg(null);
    setRedactedImg(null);
    try {
      const [orig, redacted] = await Promise.all([
        api.previewPage(d.originalPath, pNum),
        api.previewPage(d.redactedPath, pNum),
      ]);
      if (mine !== latest.current) return;
      setOriginalImg(`data:image/png;base64,${orig.image_base64}`);
      setRedactedImg(`data:image/png;base64,${redacted.image_base64}`);
      setTotalPages(orig.total_pages);
    } catch {
      // Preview failed — not critical; the panes say there is none.
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [documents]);

  useEffect(() => {
    if (expanded && documents.length > 0) {
      loadPage(docIndex, pageNum);
    }
  }, [expanded, docIndex, pageNum, loadPage, documents.length]);

  if (documents.length === 0) return null;

  const name = documents[docIndex]?.filename ?? '';
  const where = `page ${pageNum + 1}${totalPages > 0 ? ` of ${totalPages}` : ''} of ${name}`;

  const pane = (title: string, src: string | null) => (
    <figure className="m-0 overflow-hidden rounded-control border border-line">
      <figcaption className="border-b border-line bg-paper px-3 py-1.5 text-xs font-semibold text-muted">
        {title}
      </figcaption>
      <div className="flex min-h-48 items-center justify-center p-2">
        {loading ? (
          <div className="skeleton h-48 w-full" />
        ) : src ? (
          <img src={src} alt={`${title}: ${where}`} className="max-h-[440px] max-w-full object-contain" />
        ) : (
          <p className="text-sm text-muted">No preview</p>
        )}
      </div>
    </figure>
  );

  return (
    <Card as="section" className="p-0">
      <h2>
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          aria-controls={expanded ? panelId : undefined}
          className="flex w-full items-center gap-2 rounded-card px-5 py-3 text-left text-base font-semibold text-ink hover:bg-paper"
        >
          <Eye size={16} aria-hidden="true" className="text-accent" />
          <span className="flex-1">Before and after preview</span>
          {expanded ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
        </button>
      </h2>

      {expanded && (
        <div id={panelId} className="space-y-4 px-5 pb-5">
          {documents.length > 1 && (
            <div className="flex gap-1 overflow-x-auto p-1" role="group" aria-label="Document to preview">
              {documents.map((d, i) => (
                <button
                  key={d.originalPath}
                  type="button"
                  aria-pressed={i === docIndex}
                  onClick={() => { setDocIndex(i); setPageNum(0); setTotalPages(0); }}
                  className={cn(
                    'min-h-8 shrink-0 whitespace-nowrap rounded-control border px-3 py-1 font-mono text-xs',
                    i === docIndex
                      ? 'border-accent bg-primary-50 font-semibold text-accent-strong'
                      : 'border-line text-muted hover:bg-paper hover:text-ink',
                  )}
                >
                  {d.filename}
                </button>
              ))}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            {pane('Original', originalImg)}
            {pane('Blacked out', redactedImg)}
          </div>

          {totalPages > 0 && (
            <div className="flex items-center justify-center gap-3">
              <Button
                variant="secondary" size="sm" aria-label="Previous page"
                onClick={() => setPageNum((p) => Math.max(0, p - 1))} disabled={pageNum === 0}
              >
                <ChevronLeft size={16} aria-hidden="true" />
              </Button>
              <span className="text-sm text-muted">Page {pageNum + 1} of {totalPages}</span>
              <Button
                variant="secondary" size="sm" aria-label="Next page"
                onClick={() => setPageNum((p) => Math.min(totalPages - 1, p + 1))}
                disabled={pageNum >= totalPages - 1}
              >
                <ChevronRight size={16} aria-hidden="true" />
              </Button>
            </div>
          )}
          <LiveRegion message={loading ? '' : `Showing ${where}`} />
        </div>
      )}
    </Card>
  );
}
