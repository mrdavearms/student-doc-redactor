import { useCallback, useEffect, useRef } from 'react';
import { useStore } from '../store';

/**
 * Whether the screen that started a request is still the one being shown. A
 * screen stays mounted while it fades out, so "mounted" alone is not enough.
 */
export function useStillHere(): () => boolean {
  const mounted = useRef(true);
  const screen = useRef(useStore.getState().currentScreen);
  useEffect(() => {
    // Set again here: strict mode unmounts and remounts the same instance.
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  return useCallback(
    () => mounted.current && useStore.getState().currentScreen === screen.current, []);
}
