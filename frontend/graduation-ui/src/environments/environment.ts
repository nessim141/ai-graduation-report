export interface AppEnvironment {
  apiUrl: string;
  msalClientId: string;
  tenantId: string;
  apiScope: string;
  googleClientId: string;
}

declare global {
  interface Window {
    __APP_CONFIG__?: AppEnvironment;
  }
}

export const environment: AppEnvironment = window.__APP_CONFIG__ ?? {
  apiUrl: 'http://localhost:8000',
  msalClientId: '',
  tenantId: '',
  apiScope: '',
  googleClientId: '',
};
