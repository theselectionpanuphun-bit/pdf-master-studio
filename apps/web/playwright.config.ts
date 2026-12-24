import { defineConfig } from '@playwright/test'

const py = '../../.venv/Scripts/python.exe'
export default defineConfig({
  testDir: '../../tests/e2e', timeout: 60_000, workers: 3, fullyParallel: true, reporter: 'list',
  use: { baseURL: 'http://127.0.0.1:8765', channel: process.env.E2E_CHANNEL ?? 'chrome', viewport: { width: 1440, height: 900 }, screenshot: 'only-on-failure', acceptDownloads: true },
  webServer: { command: `${process.platform === 'win32' ? py.replaceAll('/', '\\') : 'python'} ../../tests/e2e/server.py`, url: 'http://127.0.0.1:8765/api/config', reuseExistingServer: false, timeout: 60_000 },
})
