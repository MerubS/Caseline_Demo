// Runs `vitest run` from the real-cased working directory.
// On Windows a lower-case drive letter in the cwd (VS Code terminals start in "c:\") makes vitest load
// itself twice, and every suite fails with "Vitest failed to find the current suite".
import { spawnSync } from 'node:child_process';
import { realpathSync } from 'node:fs';
import { join } from 'node:path';

const cwd = realpathSync.native(process.cwd());
const cli = join(cwd, 'node_modules', 'vitest', 'vitest.mjs');
const r = spawnSync(process.execPath, [cli, 'run', ...process.argv.slice(2)], { cwd, stdio: 'inherit' });
process.exit(r.status ?? 1);
