// Kept out of Walkthrough.tsx so that file exports only a component
// (React fast refresh needs that; eslint react-refresh/only-export-components).
export const WALKTHROUGH_STORAGE_KEY = 'walkthrough_dismissed';

export function resetWalkthrough() {
  localStorage.removeItem(WALKTHROUGH_STORAGE_KEY);
}
