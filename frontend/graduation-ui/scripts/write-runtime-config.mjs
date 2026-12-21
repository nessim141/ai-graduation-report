import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const projectDirectory = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repositoryDirectory = resolve(projectDirectory, '../..');
const envFile = resolve(repositoryDirectory, '.env');
const outputFile = resolve(projectDirectory, 'src/assets/runtime-config.js');

function parseEnv(contents) {
  return Object.fromEntries(
    contents.split(/\r?\n/).flatMap((line) => {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith('#')) return [];
      const separator = trimmed.indexOf('=');
      if (separator < 0) return [];
      const key = trimmed.slice(0, separator).trim();
      let value = trimmed.slice(separator + 1).trim();
      if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      }
      return [[key, value]];
    }),
  );
}

let fileValues = {};
try {
  fileValues = parseEnv(await readFile(envFile, 'utf8'));
} catch (error) {
  if (error.code !== 'ENOENT') throw error;
}

const config = {
  apiUrl: process.env.APP_API_URL ?? fileValues.APP_API_URL ?? 'http://localhost:8000',
  msalClientId: process.env.APP_MSAL_CLIENT_ID ?? fileValues.APP_MSAL_CLIENT_ID ?? '',
  tenantId: process.env.APP_TENANT_ID ?? fileValues.APP_TENANT_ID ?? '',
  apiScope: process.env.APP_API_SCOPE ?? fileValues.APP_API_SCOPE ?? '',
  googleClientId: process.env.APP_GOOGLE_CLIENT_ID ?? fileValues.APP_GOOGLE_CLIENT_ID ?? '',
};

await mkdir(dirname(outputFile), { recursive: true });
await writeFile(outputFile, `window.__APP_CONFIG__ = ${JSON.stringify(config)};\n`, 'utf8');
console.log(`Wrote public frontend runtime configuration to ${outputFile}`);
