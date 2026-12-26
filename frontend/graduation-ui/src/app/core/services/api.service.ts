import { HttpClient, HttpHeaders } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import {
  PresentationDraft,
  PresentationPlan,
  Project,
  ReportAnalysis,
  ReportSection,
  SectionUpdate,
  UploadedDocument,
} from '../../shared/models/workflow.models';

@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = environment.apiUrl;

  createProject(title: string, headers: HttpHeaders): Observable<Project> {
    return this.http.post<Project>(`${this.baseUrl}/api/projects`, { title }, { headers });
  }

  uploadDocument(file: File, projectId: string | undefined, headers: HttpHeaders): Observable<UploadedDocument> {
    const body = new FormData();
    body.append('file', file);
    if (projectId) body.append('project_id', projectId);
    return this.http.post<UploadedDocument>(`${this.baseUrl}/api/documents/upload`, body, { headers });
  }

  analyzeDocument(documentId: string, headers: HttpHeaders): Observable<ReportAnalysis> {
    return this.http.post<ReportAnalysis>(`${this.baseUrl}/api/analysis/${documentId}`, {}, { headers });
  }

  createPresentation(documentId: string, headers: HttpHeaders): Observable<PresentationDraft> {
    return this.http.post<PresentationDraft>(
      `${this.baseUrl}/api/presentations?document_id=${encodeURIComponent(documentId)}`,
      {},
      { headers },
    );
  }

  prioritize(presentationId: string, headers: HttpHeaders): Observable<{ sections: ReportSection[] }> {
    return this.http.post<{ sections: ReportSection[] }>(
      `${this.baseUrl}/api/presentations/${presentationId}/prioritize`,
      {},
      { headers },
    );
  }

  updatePriorities(
    presentationId: string,
    sections: SectionUpdate[],
    headers: HttpHeaders,
  ): Observable<{ sections: ReportSection[] }> {
    return this.http.patch<{ sections: ReportSection[] }>(
      `${this.baseUrl}/api/presentations/${presentationId}/prioritization`,
      { sections },
      { headers },
    );
  }

  approvePriorities(
    presentationId: string,
    headers: HttpHeaders,
  ): Observable<{ plan: PresentationPlan }> {
    return this.http.post<{ plan: PresentationPlan }>(
      `${this.baseUrl}/api/presentations/${presentationId}/approve-prioritization`,
      {},
      { headers },
    );
  }

  updatePlan(
    presentationId: string,
    plan: PresentationPlan,
    headers: HttpHeaders,
  ): Observable<PresentationPlan & { approved: boolean }> {
    return this.http.patch<PresentationPlan & { approved: boolean }>(
      `${this.baseUrl}/api/presentations/${presentationId}/plan`,
      { plan },
      { headers },
    );
  }

  approvePlan(presentationId: string, headers: HttpHeaders): Observable<{ approved: boolean }> {
    return this.http.post<{ approved: boolean }>(
      `${this.baseUrl}/api/presentations/${presentationId}/approve-plan`,
      {},
      { headers },
    );
  }

  exportPresentation(presentationId: string, headers: HttpHeaders): Observable<void> {
    return this.http.post<void>(
      `${this.baseUrl}/api/presentations/${presentationId}/export`,
      {},
      { headers },
    );
  }

  downloadPresentation(presentationId: string, headers: HttpHeaders): Observable<Blob> {
    return this.http.get(`${this.baseUrl}/api/presentations/${presentationId}/download`, {
      headers,
      responseType: 'blob',
    });
  }
}
