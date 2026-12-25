/**
 * Tells the app shell a run is going, so closing the window asks first. The
 * flag stays on for exactly as long as a request is pending, whatever happens
 * to the screen that started it.
 */
let pending = 0;

const tell = (value: boolean) => {
  // Optional twice: no shell in tests and browser dev, and the call is a courtesy.
  if (typeof window === 'undefined') return;
  void window.electronAPI?.setRunInProgress?.(value)?.catch?.(() => {});
};

export async function whileRunInProgress<T>(run: () => Promise<T>): Promise<T> {
  pending++;
  tell(true);
  try {
    return await run();
  } finally {
    pending--;
    if (pending === 0) tell(false);
  }
}
