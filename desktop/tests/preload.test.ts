import { describe, it, expect, vi } from 'vitest';
import { readFileSync } from 'fs';
import { resolve } from 'path';

// The preload script is sandboxed and can require nothing but 'electron', so
// its logic cannot live in a separate module. Run the real file instead, with a
// stand-in for 'electron', and look at what it hands to the page.
function loadPreload(getPathForFile: (file: unknown) => unknown) {
  const source = readFileSync(resolve(__dirname, '../electron/preload.cjs'), 'utf8');
  let api: Record<string, (...args: unknown[]) => unknown> = {};
  const electron = {
    contextBridge: { exposeInMainWorld: (_name: string, value: typeof api) => { api = value; } },
    ipcRenderer: { invoke: vi.fn(), on: vi.fn(), removeListener: vi.fn() },
    webUtils: { getPathForFile },
  };
  const requireStub = (name: string) => {
    if (name !== 'electron') throw new Error(`a sandboxed preload cannot require ${name}`);
    return electron;
  };
  new Function('require', 'process', source)(requireStub, { platform: 'darwin' });
  return api;
}

describe('getPathForFile (drag and drop)', () => {
  it('gives the path of a dropped file', () => {
    const file = new File(['x'], 'report.pdf');
    const api = loadPreload((f) => (f === file ? '/Users/me/report.pdf' : 'wrong'));
    expect(api.getPathForFile(file)).toBe('/Users/me/report.pdf');
  });

  it('gives an empty string for anything that is not a file', () => {
    const spy = vi.fn(() => '/x');
    const api = loadPreload(spy);
    for (const bad of [null, undefined, '', '/etc/passwd', 7, {}, []]) {
      expect(api.getPathForFile(bad)).toBe('');
    }
    expect(spy).not.toHaveBeenCalled();
  });

  it('gives an empty string when Electron refuses or returns something odd', () => {
    const file = new File(['x'], 'report.pdf');
    expect(loadPreload(() => { throw new Error('no'); }).getPathForFile(file)).toBe('');
    expect(loadPreload(() => undefined).getPathForFile(file)).toBe('');
  });
});
