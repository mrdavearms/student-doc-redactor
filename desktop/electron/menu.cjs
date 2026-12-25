/**
 * The application menu, as a plain template for Menu.buildFromTemplate().
 *
 * Without an explicit menu Electron ships its default one: View → Reload /
 * Force Reload (Cmd+R / Ctrl+R wipes the whole wizard mid-run), Toggle
 * Developer Tools, and on Windows a menu bar drawn across the top of the app
 * with a Help menu linking to electronjs.org.
 *
 * macOS must keep an Edit menu. On a Mac the clipboard shortcuts (Cmd+C,
 * Cmd+V, Cmd+A, Cmd+Z) are delivered through menu items, not by the text
 * field itself — remove the Edit menu and copy/paste silently stop working in
 * every text box, including the paste pathway's textarea. Windows handles
 * those shortcuts in the text field, so there the only menu is View. It is
 * hidden until Alt is pressed (autoHideMenuBar in main.cjs), but Ctrl+Plus,
 * Ctrl+Minus and Ctrl+0 work all the same.
 *
 * Kept separate from main.cjs so it can be unit-tested (see menu.test.ts).
 *
 * @param {{ platform: string, isPackaged: boolean, appName: string }} opts
 * @returns {object[]}
 */
function buildMenuTemplate({ platform, isPackaged, appName }) {
  const view = {
    label: 'View',
    submenu: [
      { role: 'resetZoom' },
      { role: 'zoomIn' },
      // "Zoom in" is Ctrl/Cmd and Plus, which is Shift and = on most keyboards.
      // This hidden twin lets people press it without Shift.
      {
        role: 'zoomIn',
        accelerator: 'CommandOrControl+=',
        visible: false,
        acceleratorWorksWhenHidden: true,
      },
      { role: 'zoomOut' },
      ...(isPackaged ? [] : [{ type: 'separator' }, { role: 'toggleDevTools' }]),
    ],
  };

  if (platform !== 'darwin') return [view];

  return [
    {
      label: appName,
      submenu: [
        { role: 'about' },
        { type: 'separator' },
        { role: 'hide' },
        { role: 'hideOthers' },
        { role: 'unhide' },
        { type: 'separator' },
        { role: 'quit' },
      ],
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'undo' },
        { role: 'redo' },
        { type: 'separator' },
        { role: 'cut' },
        { role: 'copy' },
        { role: 'paste' },
        { role: 'selectAll' },
      ],
    },
    view,
    {
      label: 'Window',
      submenu: [{ role: 'minimize' }, { role: 'zoom' }],
    },
  ];
}

module.exports = { buildMenuTemplate };
