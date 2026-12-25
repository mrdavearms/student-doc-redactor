// Accessibility scan for screen tests. axe-core checks roles, names, labels
// and structure. It cannot judge colour contrast in jsdom (nothing is painted),
// so contrast is tested separately against the design tokens.
import axe from 'axe-core';

export async function axeViolations(container: Element): Promise<string[]> {
  const results = await axe.run(container, {
    rules: { 'color-contrast': { enabled: false } },
  });
  return results.violations.map(
    (v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(', ')})`,
  );
}
