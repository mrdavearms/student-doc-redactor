import { useState } from 'react';
import { OctagonAlert, ChevronDown, ChevronUp, RotateCcw } from 'lucide-react';
import { Button, Card } from './ui';

interface Props {
  error: Error;
  onReset: () => void;
}

export default function ErrorFallback({ error, onReset }: Props) {
  const [showDetails, setShowDetails] = useState(false);

  return (
    <main className="flex min-h-screen items-center justify-center bg-paper p-8">
      <Card className="w-full max-w-md p-8 text-center">
        <div role="alert">
          <OctagonAlert size={32} aria-hidden="true" className="mx-auto mb-3 text-danger" />
          <h1 className="mb-2 font-serif text-lg font-bold">Something went wrong</h1>
          <p className="mb-6 text-sm text-muted">
            The app hit an unexpected problem. Your files are unaffected. Click below to start over.
          </p>
        </div>

        <Button onClick={onReset}>
          <RotateCcw size={16} aria-hidden="true" /> Start over
        </Button>

        <div>
          <Button
            variant="quiet"
            size="sm"
            className="mt-3"
            aria-expanded={showDetails}
            onClick={() => setShowDetails((v) => !v)}
          >
            {showDetails ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
            Technical details
          </Button>
        </div>

        {showDetails && (
          <pre className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap rounded-control border border-line bg-paper p-3 text-left font-mono text-xs">
            {error.message}
            {error.stack ? `\n\n${error.stack}` : ''}
          </pre>
        )}
      </Card>
    </main>
  );
}
