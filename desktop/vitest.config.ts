import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

// Pure-module tests (*.test.ts) run in Node. Screen and component tests
// (*.test.tsx) opt into a browser-like DOM with a first-line
// `// @vitest-environment jsdom` comment, so the fast tests stay fast.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'node',
    include: ['tests/**/*.test.ts', 'tests/**/*.test.tsx'],
    setupFiles: ['tests/helpers/setup.ts'],
  },
});
