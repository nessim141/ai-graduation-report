import { AfterViewInit, Component, inject } from '@angular/core';
import { CommonModule, NgFor, NgIf } from '@angular/common';
import { HttpErrorResponse, HttpHeaders } from '@angular/common/http';
import { FormsModule } from '@angular/forms';
import type { PublicClientApplication } from '@azure/msal-browser';
import { ApiService } from './core/services/api.service';
import { environment } from '../environments/environment';
import {
  ContentTreatment,
  PresentationPlan,
  ReportAnalysis,
  ReportSection,
  SectionPriority,
  SectionUpdate,
} from './shared/models/workflow.models';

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
  imports: [CommonModule, NgFor, NgIf, FormsModule],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
})
export class AppComponent implements AfterViewInit {
  private readonly api = inject(ApiService);
  private msal: PublicClientApplication | null = null;
  private msalInitialization: Promise<PublicClientApplication | null> | null = null;

  readonly priorities: SectionPriority[] = ['critical', 'high', 'medium', 'low'];
  readonly treatments: ContentTreatment[] = [
    'dedicated_slide',
    'supporting_content',
    'condense',
    'exclude',
  ];
  status = 'Create a project and upload a PDF or DOCX report';
  actionPending = false;
  projectTitle = '';
  projectId = '';
  documentId = '';
  presentationId = '';
  analysis: ReportAnalysis | null = null;
  sections: ReportSection[] = [];
  private originalSections: ReportSection[] = [];
  plan: PresentationPlan | null = null;
  planApproved = false;
  step: 'upload' | 'prioritization' | 'plan' = 'upload';
  signedIn = false;
  userName = '';
  readonly googleEnabled = Boolean(environment.googleClientId);
  private googleToken: string | null = null;
  private authProvider: 'google' | 'microsoft' | null = null;

  constructor() {
    void this.initializeAuth();
  }

  ngAfterViewInit(): void {
    if (this.googleEnabled) void this.initializeGoogleSignIn();
  }

  get durationTotal(): number {
    return this.plan?.slides.reduce((total, slide) => total + Number(slide.duration_seconds || 0), 0) ?? 0;
  }

  get durationValid(): boolean {
    return this.plan?.slides.length === 1 && this.durationTotal === 1200;
  }

  private async initializeAuth(): Promise<void> {
    await this.getMsal();
  }

  private async getMsal(): Promise<PublicClientApplication | null> {
    if (!environment.msalClientId) return null;
    if (!this.msalInitialization) {
      this.msalInitialization = (async () => {
        const { PublicClientApplication } = await import('@azure/msal-browser');
        const instance = new PublicClientApplication({
          auth: {
            clientId: environment.msalClientId,
            authority: `https://login.microsoftonline.com/${environment.tenantId}`,
            redirectUri: window.location.origin,
          },
          cache: { cacheLocation: 'localStorage' },
        });
        await instance.initialize();
        await instance.handleRedirectPromise();
        this.msal = instance;
        const account = instance.getAllAccounts()[0];
        if (account) {
          this.signedIn = true;
          this.userName = account.username;
          this.authProvider = 'microsoft';
          this.status = `Signed in as ${account.username}`;
        }
        return instance;
      })();
    }
    return this.msalInitialization;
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
    const msal = await this.getMsal();
    if (!msal) {
      this.status = 'Configure Microsoft Entra ID before Azure deployment';
      return;
    }
    await msal.loginRedirect({ scopes: [environment.apiScope] });
  }

  signInGoogle(): void {
    if (!this.googleEnabled) {
      this.status = 'Add your Google OAuth Web client ID to environment settings to enable Google sign-in';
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
    const msal = await this.getMsal();
    if (msal) await msal.logoutRedirect();
  }

  upload(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file && this.beginAction()) void this.createProjectAndUpload(file);
  }

  private async createProjectAndUpload(file: File): Promise<void> {
    try {
      const headers = await this.authenticatedHeaders();
      if (!headers) {
        this.finishAction();
        return;
      }
      this.status = 'Creating project...';
      const title = this.projectTitle.trim() || file.name.replace(/\.[^.]+$/, '');
      this.api.createProject(title, headers).subscribe({
        next: (project) => {
          this.projectId = project.project_id;
          this.status = 'Uploading and extracting the report...';
          this.api.uploadDocument(file, project.project_id, headers).subscribe({
            next: (document) => {
              this.documentId = document.document_id;
              this.projectId = document.project_id;
              this.step = 'upload';
              this.status = `Uploaded ${document.filename}. Analyze it to review its chapters.`;
              this.finishAction();
            },
            error: (error) => {
              this.status = this.requestFailureMessage(error, 'Upload failed. Check that the backend is running and the report is a valid PDF or DOCX.');
              this.finishAction();
            },
          });
        },
        error: (error) => {
          this.status = this.requestFailureMessage(error, 'Project creation failed. Check that the backend is running.');
          this.finishAction();
        },
      });
    } catch {
      this.status = 'Could not authenticate or start the upload.';
      this.finishAction();
    }
  }

  analyzeReport(): void {
    if (!this.documentId || !this.beginAction()) return;
    void this.startAnalysis();
  }

  private async startAnalysis(): Promise<void> {
    try {
      const headers = await this.authenticatedHeaders();
      if (!headers) {
        this.finishAction();
        return;
      }
      this.status = 'Extracting report sections and preparing initial recommendations...';
      this.api.analyzeDocument(this.documentId, headers).subscribe({
        next: (analysis) => {
          this.analysis = analysis;
          this.api.createPresentation(this.documentId, headers).subscribe({
            next: (draft) => {
              this.presentationId = draft.presentation_id;
              this.api.prioritize(draft.presentation_id, headers).subscribe({
                next: (result) => {
                  this.sections = result.sections;
                  this.originalSections = structuredClone(result.sections);
                  this.step = 'prioritization';
                  this.status = `${analysis.section_count} report sections extracted. Review and approve their priorities.`;
                  this.finishAction();
                },
                error: (error) => {
                  this.status = this.requestFailureMessage(error, 'Section prioritization failed.');
                  this.finishAction();
                },
              });
            },
            error: (error) => {
              this.status = this.requestFailureMessage(error, 'Could not create a presentation draft.');
              this.finishAction();
            },
          });
        },
        error: (error) => {
          this.status = this.requestFailureMessage(error, 'Report analysis failed.');
          this.finishAction();
        },
      });
    } catch {
      this.status = 'Could not authenticate or start report analysis.';
      this.finishAction();
    }
  }

  approvePrioritization(): void {
    if (!this.beginAction()) return;
    void this.savePrioritization();
  }

  private async savePrioritization(): Promise<void> {
    try {
      const headers = await this.authenticatedHeaders();
      if (!headers || !this.presentationId) {
        this.finishAction();
        return;
      }
      const changes = this.collectSectionChanges();
      const save = changes.length
        ? this.api.updatePriorities(this.presentationId, changes, headers)
        : this.api.prioritize(this.presentationId, headers);
      this.status = 'Saving your section decisions and creating the slide plan...';
      save.subscribe({
        next: (saved) => {
          this.sections = saved.sections;
          this.api.approvePriorities(this.presentationId, headers).subscribe({
            next: (result) => {
              this.plan = result.plan;
              this.planApproved = false;
              this.step = 'plan';
              this.status = 'Review the single-slide plan and confirm its 20-minute timing.';
              this.finishAction();
            },
            error: (error) => {
              this.status = this.requestFailureMessage(error, 'Could not approve prioritization or create the plan.');
              this.finishAction();
            },
          });
        },
        error: (error) => {
          this.status = this.requestFailureMessage(error, 'Could not save your section decisions.');
          this.finishAction();
        },
      });
    } catch {
      this.status = 'Could not authenticate or save prioritization.';
      this.finishAction();
    }
  }

  private collectSectionChanges(): SectionUpdate[] {
    return this.sections.flatMap((section) => {
      const original = this.originalSections.find((item) => item.section_id === section.section_id);
      if (!original) return [];
      const update: SectionUpdate = { section_id: section.section_id };
      if (section.priority !== original.priority) update.priority = section.priority;
      if (section.treatment !== original.treatment) update.treatment = section.treatment;
      if (section.mandatory !== original.mandatory) update.mandatory = section.mandatory;
      if ((section.user_instructions || null) !== (original.user_instructions || null)) {
        update.user_instructions = section.user_instructions;
      }
      return Object.keys(update).length > 1 ? [update] : [];
    });
  }

  savePlan(): void {
    if (!this.plan || !this.durationValid) {
      this.status = `Plan must have 1 slide and total exactly 1,200 seconds; currently ${this.durationTotal} seconds.`;
      return;
    }
    if (!this.beginAction()) return;
    void this.persistPlan();
  }

  private async persistPlan(): Promise<void> {
    try {
      const headers = await this.authenticatedHeaders();
      if (!headers || !this.plan) {
        this.finishAction();
        return;
      }
      this.status = 'Saving and validating the slide plan...';
      this.api.updatePlan(this.presentationId, this.plan, headers).subscribe({
        next: (plan) => {
          this.plan = plan;
          this.planApproved = false;
          this.status = 'Plan saved. Approve it when you are ready.';
          this.finishAction();
        },
        error: (error) => {
          this.status = this.requestFailureMessage(error, 'Plan validation failed. Check slide count, durations, and section references.');
          this.finishAction();
        },
      });
    } catch {
      this.status = 'Could not authenticate or save the slide plan.';
      this.finishAction();
    }
  }

  approvePlan(): void {
    if (!this.durationValid) {
      this.status = 'The plan must contain 1 slide totaling exactly 1,200 seconds.';
      return;
    }
    if (!this.beginAction()) return;
    void this.confirmPlan();
  }

  private async confirmPlan(): Promise<void> {
    try {
      const headers = await this.authenticatedHeaders();
      if (!headers) {
        this.finishAction();
        return;
      }
      this.api.updatePlan(this.presentationId, this.plan!, headers).subscribe({
        next: () => this.api.approvePlan(this.presentationId, headers).subscribe({
          next: () => {
            this.planApproved = true;
            this.status = 'The single-slide plan is approved. You can export the editable PowerPoint.';
            this.finishAction();
          },
          error: (error) => {
            this.status = this.requestFailureMessage(error, 'Plan approval failed.');
            this.finishAction();
          },
        }),
        error: (error) => {
          this.status = this.requestFailureMessage(error, 'Plan validation failed. The plan was not approved.');
          this.finishAction();
        },
      });
    } catch {
      this.status = 'Could not authenticate or approve the slide plan.';
      this.finishAction();
    }
  }

  download(): void {
    if (!this.planApproved) {
      this.status = 'Approve the slide plan before exporting.';
      return;
    }
    if (!this.beginAction()) return;
    void this.exportPresentation();
  }

  private async exportPresentation(): Promise<void> {
    try {
      const headers = await this.authenticatedHeaders();
      if (!headers) {
        this.finishAction();
        return;
      }
      this.status = 'Rendering the editable PowerPoint...';
      this.api.exportPresentation(this.presentationId, headers).subscribe({
        next: () => this.api.downloadPresentation(this.presentationId, headers).subscribe({
          next: (blob) => {
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = 'graduation-presentation.pptx';
            link.click();
            URL.revokeObjectURL(url);
            this.status = 'PowerPoint downloaded.';
            this.finishAction();
          },
          error: (error) => {
            this.status = this.requestFailureMessage(error, 'PowerPoint download failed.');
            this.finishAction();
          },
        }),
        error: (error) => {
          this.status = this.requestFailureMessage(error, 'PowerPoint export failed.');
          this.finishAction();
        },
      });
    } catch {
      this.status = 'Could not authenticate or export the presentation.';
      this.finishAction();
    }
  }

  private beginAction(): boolean {
    if (this.actionPending) return false;
    this.actionPending = true;
    return true;
  }

  private finishAction(): void {
    this.actionPending = false;
  }

  private requestFailureMessage(error: unknown, fallback: string): string {
    if (error instanceof HttpErrorResponse && error.status === 429) {
      const retryAfter = error.headers.get('Retry-After');
      return retryAfter
        ? `Request limit reached. Try again in ${retryAfter} seconds.`
        : 'Request limit reached. Please try again shortly.';
    }
    return fallback;
  }

  sectionLabel(section: ReportSection): string {
    return section.section_number ? `${section.section_number} ${section.title}` : section.title;
  }

  sectionIndent(section: ReportSection): number {
    let depth = 0;
    let parentId = section.parent_id;
    while (parentId) {
      depth += 1;
      parentId = this.sections.find((candidate) => candidate.section_id === parentId)?.parent_id ?? null;
    }
    return Math.min(depth, 4) * 22;
  }

  treatmentLabel(treatment: ContentTreatment): string {
    return treatment.replaceAll('_', ' ');
  }

  private async authenticatedHeaders(): Promise<HttpHeaders | null> {
    if (this.googleToken) return new HttpHeaders({ Authorization: `Bearer ${this.googleToken}` });
    const msal = await this.getMsal();
    if (!msal) return new HttpHeaders();
    if (!this.signedIn) {
      this.status = 'Sign in before using the application';
      return null;
    }
    const account = msal.getAllAccounts()[0];
    if (!account) {
      this.status = 'Sign in before using the application';
      return null;
    }
    const result = await msal.acquireTokenSilent({ account, scopes: [environment.apiScope] });
    return new HttpHeaders({ Authorization: `Bearer ${result.accessToken}` });
  }
}
