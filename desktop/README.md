# Desktop app (developer note)

The window side of the Bulk Redaction Tool: Electron, React, Vite and Tailwind. It talks to the FastAPI engine in `../backend` over `127.0.0.1:8765`.

Set up the Python environment in the repository root first (see the main [README](../README.md)). Development mode starts the engine from `../venv`.

```bash
npm install
npm run dev:electron   # Vite, Electron and the engine
npm test               # unit and screen tests
npm run lint
npm run build          # type check and production build
```

- `electron/` main process, preload and updater
- `src/` React screens, store and API client
- `tests/` tests; screen tests are in `tests/screens`

Installers: `npm run dist:mac` (Apple Silicon) or `npm run dist:win` (64-bit). Both expect the bundled Python and Tesseract made by the scripts in `../scripts`. Releases are made by GitHub Actions, not from a developer machine.

Design constraints are in the `CLAUDE.md` files in this folder and in `electron/`.
