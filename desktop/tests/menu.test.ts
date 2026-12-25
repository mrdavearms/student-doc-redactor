import { describe, it, expect } from 'vitest';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { buildMenuTemplate } from '../electron/menu.cjs';

type Item = { label?: string; role?: string; submenu?: Item[] };

const roles = (template: Item[] | null): string[] =>
  (template ?? []).flatMap((m) => (m.submenu ?? []).map((i) => i.role ?? ''));

const mac = (isPackaged: boolean) =>
  buildMenuTemplate({ platform: 'darwin', isPackaged, appName: 'Redaction Tool' }) as Item[];
const win = (isPackaged: boolean) =>
  buildMenuTemplate({ platform: 'win32', isPackaged, appName: 'Redaction Tool' }) as Item[] | null;

describe('buildMenuTemplate — macOS', () => {
  it('keeps the Edit roles, or copy/paste stop working in text fields', () => {
    const r = roles(mac(true));
    for (const role of ['undo', 'redo', 'cut', 'copy', 'paste', 'selectAll']) {
      expect(r).toContain(role);
    }
  });

  it('has an app menu with About, Hide and Quit, and a Window menu', () => {
    const r = roles(mac(true));
    for (const role of ['about', 'hide', 'quit', 'minimize', 'zoom']) {
      expect(r).toContain(role);
    }
    expect(mac(true)[0].label).toBe('Redaction Tool');
  });

  it('never offers reload, which wipes the wizard', () => {
    for (const packaged of [true, false]) {
      const r = roles(mac(packaged));
      expect(r).not.toContain('reload');
      expect(r).not.toContain('forceReload');
    }
  });

  it('offers developer tools only in development', () => {
    expect(roles(mac(true))).not.toContain('toggleDevTools');
    expect(roles(mac(false))).toContain('toggleDevTools');
  });
});

describe('buildMenuTemplate — zoom', () => {
  it.each([
    ['macOS', mac],
    ['Windows', win],
  ])('offers zoom in, zoom out and actual size on %s, packaged or not', (_name, build) => {
    for (const packaged of [true, false]) {
      const view = (build(packaged) ?? []).find((m) => m.label === 'View');
      const r = (view?.submenu ?? []).map((i) => i.role);
      for (const role of ['zoomIn', 'zoomOut', 'resetZoom']) expect(r).toContain(role);
    }
  });

  it('also zooms in on the unshifted = key, without a second visible item', () => {
    const view = mac(true).find((m) => m.label === 'View');
    const zoomIns = (view?.submenu ?? []).filter((i) => i.role === 'zoomIn') as
      { accelerator?: string; visible?: boolean }[];
    expect(zoomIns.filter((i) => i.visible !== false)).toHaveLength(1);
    expect(zoomIns.find((i) => i.visible === false)?.accelerator).toBe('CommandOrControl+=');
  });
});

describe('buildMenuTemplate — Windows', () => {
  const ZOOM = ['resetZoom', 'zoomIn', 'zoomIn', 'zoomOut'];

  it('has nothing but the zoom items when packaged: no reload, help or developer tools', () => {
    expect(win(true)).toHaveLength(1);
    expect(roles(win(true))).toEqual(ZOOM);
  });

  it('adds only developer tools in development', () => {
    expect(roles(win(false)).filter((r) => r)).toEqual([...ZOOM, 'toggleDevTools']);
  });
});
