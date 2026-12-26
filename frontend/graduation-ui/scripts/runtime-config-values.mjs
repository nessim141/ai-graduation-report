const publicKeys = new Set([
  'APP_API_URL',
  'APP_MSAL_CLIENT_ID',
  'APP_TENANT_ID',
  'APP_API_SCOPE',
  'APP_GOOGLE_CLIENT_ID',
]);

export function parsePublicEnv(contents) {
  return Object.fromEntries(
    contents.split(/\r?\n/).flatMap((line) => {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith('#')) return [];
      const separator = trimmed.indexOf('=');
      if (separator < 0) return [];
      const key = trimmed.slice(0, separator).trim();
      if (!publicKeys.has(key)) return [];
      let value = trimmed.slice(separator + 1).trim();
      if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      }
      return [[key, value]];
    }),
  );
}

export function getRuntimeConfig(environment, fileValues) {
  return {
    apiUrl: environment.APP_API_URL ?? fileValues.APP_API_URL ?? 'http://localhost:8000',
    msalClientId: environment.APP_MSAL_CLIENT_ID ?? fileValues.APP_MSAL_CLIENT_ID ?? '',
    tenantId: environment.APP_TENANT_ID ?? fileValues.APP_TENANT_ID ?? '',
    apiScope: environment.APP_API_SCOPE ?? fileValues.APP_API_SCOPE ?? '',
    googleClientId: environment.APP_GOOGLE_CLIENT_ID ?? fileValues.APP_GOOGLE_CLIENT_ID ?? '',
  };
}
