import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { getRuntimeConfig, parsePublicEnv } from './runtime-config-values.mjs';

const projectDirectory = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repositoryDirectory = resolve(projectDirectory, '../..');
const envFile = resolve(repositoryDirectory, '.env');
const outputFile = resolve(projectDirectory, 'src/assets/runtime-config.js');

let fileValues = {};
try {
  fileValues = parsePublicEnv(await readFile(envFile, 'utf8'));
} catch (error) {
  if (error.code !== 'ENOENT') throw error;
}

const config = getRuntimeConfig(process.env, fileValues);

await mkdir(dirname(outputFile), { recursive: true });
await writeFile(outputFile, `window.__APP_CONFIG__ = ${JSON.stringify(config)};\n`, 'utf8');
console.log(`Wrote public frontend runtime configuration to ${outputFile}`);
