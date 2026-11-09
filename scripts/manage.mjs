// Shared Windows/Linux entry points; all paths are relative to this checkout.
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { spawnSync } from 'node:child_process';

const root = fileURLToPath(new URL('../', import.meta.url));
const windows = process.platform === 'win32';
const python = path.join(root, '.venv', windows ? 'Scripts/python.exe' : 'bin/python');
const env = { ...process.env, PYTHONUTF8: '1', PYTHONUNBUFFERED: '1' };

function run(command, args = []) {
  const result = spawnSync(command, args, { cwd: root, env, stdio: 'inherit' });
  if (result.error) throw new Error(`${command}: ${result.error.message}`);
  if (result.signal) throw new Error(`${command} stopped by ${result.signal}`);
  if (result.status !== 0) process.exit(result.status ?? 1);
}

function available(command, args) {
  const result = spawnSync(command, args, { cwd: root, env, stdio: 'ignore' });
  return !result.error && result.status === 0;
}

function npm(args) {
  // npm_execpath avoids shell quoting and npm.cmd execution differences on Windows.
  if (!process.env.npm_execpath) throw new Error('Run this command through npm run.');
  run(process.execPath, [process.env.npm_execpath, ...args]);
}

function requireEnvironment() {
  if (!existsSync(python)) throw new Error('Missing local Python environment. Run npm run setup first.');
}

function setup() {
  const uv = available('uv', ['--version']);
  if (!existsSync(python)) {
    if (existsSync(path.join(root, '.venv'))) {
      throw new Error('The existing .venv is incomplete or belongs to another OS. Rename it and run setup again.');
    }
    const candidates = windows ? [['py', '-3'], ['python'], ['python3']] : [['python3'], ['python']];
    const base = candidates.find(([command, ...args]) => available(command, [...args, '-c',
      'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)']));
    if (!base) throw new Error('Install Python 3.10+ (recommended: 3.11) and add it to PATH.');
    if (uv) {
      const found = spawnSync(base[0], [...base.slice(1), '-c', 'import sys; print(sys.executable)'],
        { cwd: root, env, encoding: 'utf8' });
      if (found.error || found.status !== 0) throw new Error('Cannot locate the Python executable.');
      run('uv', ['venv', '--seed', '--python', found.stdout.trim(), '.venv']);
    } else {
      console.log('Creating .venv (Ubuntu may require python3-venv and python3-pip).');
      run(base[0], [...base.slice(1), '-m', 'venv', '.venv']);
    }
  }
  if (uv) run('uv', ['pip', 'install', '--python', python, '-r', 'server/requirements.lock']);
  else run(python, ['-m', 'pip', 'install', '-r', 'server/requirements.lock']);
  npm(['ci']);
  npm(['run', 'build']);
  console.log('Setup complete. Run npm run ocr:prepare once online, then npm start.');
}

try {
  const [major, minor] = process.versions.node.split('.').map(Number);
  if (!(major === 20 && minor >= 19 || major === 22 && minor >= 12 || major > 22)) {
    throw new Error('Node.js 20.19+ or 22.12+ is required by Vite.');
  }
  const action = process.argv[2];
  if (action === 'setup') setup();
  else {
    requireEnvironment();
    if (action === 'start') {
      if (!existsSync(path.join(root, 'client/dist/index.html'))) {
        throw new Error('Missing frontend build. Run npm run build or npm run setup.');
      }
      const port = process.env.OFFICE_PORT || '4932';
      if (!/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
        throw new Error('OFFICE_PORT must be between 1 and 65535.');
      }
      console.log(`Froffice: http://127.0.0.1:${port}/ (Ctrl+C to stop)`);
      run(python, ['-m', 'uvicorn', 'server.main:app', '--host', '127.0.0.1', '--port', port]);
    } else if (action === 'test') run(python, ['test_suite.py']);
    else if (action === 'ocr') run(python, ['-m', 'scripts.prepare_ocr']);
    else throw new Error(`Unknown action: ${action}`);
  }
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
