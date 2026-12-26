/** One line of the redact completion screen's scanned-pages panel.
 *  `count` is the selected items on scanned pages; it is 0 when the only
 *  warning is the common-word note or the pictures, and "0 items" would read
 *  as all clear. `warnings` is what the engine said about the document. */
export function ocrWarningLine(filename: string, count: number, warnings: string[] = []): string {
  const look = warnings.map((w) => w.match(/Look at the pictures on .*$/)?.[0]).find(Boolean);
  const found = count > 0
    ? `${count} item${count === 1 ? ' was' : 's were'} found on scanned pages.`
    : look ? '' : 'has scanned pages to check.';
  return `${filename}: ${[found, look].filter(Boolean).join(' ')}`;
}
