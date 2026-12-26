import assert from 'node:assert/strict';
import test from 'node:test';
import { getRuntimeConfig, parsePublicEnv } from '../scripts/runtime-config-values.mjs';

test('public runtime settings parser excludes backend Azure settings', () => {
  assert.deepEqual(parsePublicEnv([
    'APP_API_URL=https://api.example.test',
    'AZURE_FOUNDRY_ENDPOINT=https://foundry.example.test',
    'DATABASE_URL=postgresql://private',
    'APPLICATIONINSIGHTS_CONNECTION_STRING=private',
  ].join('\n')), {
    APP_API_URL: 'https://api.example.test',
  });
});

test('runtime config uses local env values and safe defaults', () => {
  assert.deepEqual(getRuntimeConfig({}, { APP_API_URL: 'http://localhost:8000' }), {
    apiUrl: 'http://localhost:8000',
    msalClientId: '',
    tenantId: '',
    apiScope: '',
    googleClientId: '',
  });
});

test('process environment overrides values loaded from .env', () => {
  assert.deepEqual(getRuntimeConfig(
    { APP_API_URL: 'https://api.example.test', APP_GOOGLE_CLIENT_ID: 'public-client' },
    { APP_API_URL: 'http://localhost:8000', APP_GOOGLE_CLIENT_ID: 'local-client' },
  ), {
    apiUrl: 'https://api.example.test',
    msalClientId: '',
    tenantId: '',
    apiScope: '',
    googleClientId: 'public-client',
  });
});
