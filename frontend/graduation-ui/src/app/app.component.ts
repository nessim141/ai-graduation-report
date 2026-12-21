import { AfterViewInit, Component, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { CommonModule } from '@angular/common';
import { HttpHeaders } from '@angular/common/http';
import { PublicClientApplication } from '@azure/msal-browser';
import { environment } from '../environments/environment';

interface GoogleCredentialResponse {
  credential: string;
}

interface GoogleIdentityServices {
  accounts: {
    id: {
      initialize(options: {
        client_id: string;
        callback: (response: GoogleCredentialResponse) => void;
      }): void;
      renderButton(element: HTMLElement, options: { theme: string; size: string; text: string; shape: string }): void;
      disableAutoSelect(): void;
    };
  };
}

declare global {
  interface Window {
    google?: GoogleIdentityServices;
  }
}

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
})
export class AppComponent implements AfterViewInit {
  private http = inject(HttpClient);
  private msal = environment.msalClientId
    ? new PublicClientApplication({
        auth: {
          clientId: environment.msalClientId,
          authority: `https://login.microsoftonline.com/${environment.tenantId}`,
          redirectUri: window.location.origin,
        },
        cache: { cacheLocation: 'localStorage' },
      })
    : null;

  status = 'Choose a PDF or DOCX report';
  presentation: any = null;
  documentId = '';
  signedIn = false;
  userName = '';
  readonly googleEnabled = Boolean(environment.googleClientId);
  private googleToken: string | null = null;
  private authProvider: 'google' | 'microsoft' | null = null;

  constructor() {
    this.initializeAuth();
  }

  ngAfterViewInit(): void {
    if (this.googleEnabled) void this.initializeGoogleSignIn();
  }

  private async initializeAuth(): Promise<void> {
    if (!this.msal) return;
    await this.msal.initialize();
    await this.msal.handleRedirectPromise();
    const account = this.msal.getAllAccounts()[0];
    if (account) {
      this.signedIn = true;
      this.userName = account.username;
      this.authProvider = 'microsoft';
      this.status = `Signed in as ${account.username}`;
    }
  }

  private async initializeGoogleSignIn(): Promise<void> {
    try {
      const google = await this.loadGoogleIdentityServices();
      const button = document.getElementById('googleSignInButton');
      if (!button) return;

      google.accounts.id.initialize({
        client_id: environment.googleClientId,
        callback: (response) => {
          this.googleToken = response.credential;
          this.authProvider = 'google';
          this.signedIn = true;
          this.userName = 'Google account';
          this.status = 'Signed in with Google';
        },
      });
      google.accounts.id.renderButton(button, {
        theme: 'outline',
        size: 'large',
        text: 'signin_with',
        shape: 'rectangular',
      });
    } catch {
      this.status = 'Google sign-in could not be loaded';
    }
  }

  private loadGoogleIdentityServices(): Promise<GoogleIdentityServices> {
    if (window.google) return Promise.resolve(window.google);

    return new Promise((resolve, reject) => {
      const script = document.querySelector<HTMLScriptElement>(
        'script[src="https://accounts.google.com/gsi/client"]',
      );
      if (!script) {
        reject(new Error('Google Identity Services script is missing'));
        return;
      }

      const onLoad = () => {
        if (window.google) resolve(window.google);
        else reject(new Error('Google Identity Services did not initialize'));
      };
      script.addEventListener('load', onLoad, { once: true });
      script.addEventListener('error', () => reject(new Error('Google Identity Services failed to load')), { once: true });
      if (window.google) onLoad();
    });
  }

  async signIn(): Promise<void> {
    if (!this.msal) {
      this.status = 'Configure Microsoft Entra ID before Azure deployment';
      return;
    }
    await this.msal.loginRedirect({
      scopes: [environment.apiScope],
    });
  }

  signInGoogle(): void {
    if (!this.googleEnabled) {
      this.status = 'Add your Google OAuth Web client ID to environment.ts to enable Google sign-in';
    }
  }

  async signOut(): Promise<void> {
    if (this.authProvider === 'google') {
      window.google?.accounts.id.disableAutoSelect();
      this.googleToken = null;
      this.signedIn = false;
      this.userName = '';
      this.authProvider = null;
      this.status = 'Signed out';
      return;
    }
    if (this.msal) await this.msal.logoutRedirect();
  }

  private async authenticatedHeaders(): Promise<HttpHeaders | null> {
    if (this.googleToken) {
      return new HttpHeaders({ Authorization: `Bearer ${this.googleToken}` });
    }
    if (!this.msal) return new HttpHeaders();
    if (!this.signedIn) {
      this.status = 'Sign in before using the application';
      return null;
    }
    const account = this.msal.getAllAccounts()[0];
    if (!account) {
      this.status = 'Sign in before using the application';
      return null;
    }
    const result = await this.msal.acquireTokenSilent({
      account,
      scopes: [environment.apiScope],
    });
    return new HttpHeaders({ Authorization: `Bearer ${result.accessToken}` });
  }

  upload(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    void this.uploadFile(file);
  }

  private async uploadFile(file: File): Promise<void> {
    const headers = await this.authenticatedHeaders();
    if (!headers) return;
    const form = new FormData();
    form.append('file', file);
    this.status = 'Uploading and extracting...';
    this.http.post<any>(`${environment.apiUrl}/api/documents/upload`, form, { headers }).subscribe({
      next: (result) => {
        this.documentId = result.document_id;
        this.status = `Extracted ${result.page_count ?? 'unknown'} pages`;
      },
      error: () => this.status = 'Upload failed',
    });
  }

  generate(): void {
    if (!this.documentId) {
      this.status = 'Upload a report first';
      return;
    }
    void this.generatePresentation();
  }

  private async generatePresentation(): Promise<void> {
    const headers = await this.authenticatedHeaders();
    if (!headers) return;
    this.status = 'Creating presentation outline...';
    this.http.post<any>(`${environment.apiUrl}/api/presentations?document_id=${this.documentId}`, {}, { headers }).subscribe({
      next: (result) => {
        this.presentation = result;
        this.status = `Generated ${result.slides.length} slides`;
      },
      error: () => this.status = 'Presentation generation failed',
    });
  }

  download(): void {
    if (!this.presentation) return;
    const id = this.presentation.presentation_id;
    void this.downloadPresentation(id);
  }

  private async downloadPresentation(id: string): Promise<void> {
    const headers = await this.authenticatedHeaders();
    if (!headers) return;
    this.http.post<any>(`${environment.apiUrl}/api/presentations/${id}/generate`, {}, { headers }).subscribe({
      next: () => void this.fetchDownload(id, headers),
      error: () => this.status = 'PowerPoint export failed',
    });
  }

  private async fetchDownload(id: string, headers: HttpHeaders): Promise<void> {
    const response = await fetch(`${environment.apiUrl}/api/presentations/${id}/download`, {
      headers: { Authorization: headers.get('Authorization') || '' },
    });
    if (!response.ok) {
      this.status = 'PowerPoint download failed';
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'graduation-presentation.pptx';
    link.click();
    URL.revokeObjectURL(url);
  }
}
