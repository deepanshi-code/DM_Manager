// Starts the API + built dashboard for the e2e tests on a throwaway database.
// The data folder is wiped first so every run starts from the same synthetic demo inbox.
// Runs src/index.js directly (not `npm start`) so server/.env is never loaded.
import { rmSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const root = fileURLToPath(new URL('..', import.meta.url));
const dataDir = path.join(root, '.e2e-data');
rmSync(dataDir, { recursive: true, force: true });

const env = {
  ...process.env,
  AUTH: 'off',
  SERVE_CLIENT: 'true',
  DEMO_SEED: 'true',
  SENDER: 'simulated',
  SIM_SEND_FAIL_RATE: '0',
  SLA_SECONDS: '3600',
  PORT: process.env.E2E_PORT || '4310',
  PGLITE_DIR: path.join(dataDir, 'pglite'),
};
delete env.DATABASE_URL; // always PGlite, never a real Postgres

const child = spawn(process.execPath, ['src/index.js'], { cwd: path.join(root, 'server'), env, stdio: 'inherit' });
const stop = () => child.kill();
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
child.on('exit', (code) => process.exit(code ?? 0));
