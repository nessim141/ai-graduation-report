export type SectionPriority = 'critical' | 'high' | 'medium' | 'low';
export type ContentTreatment = 'dedicated_slide' | 'supporting_content' | 'condense' | 'exclude';

export interface UploadedDocument {
  document_id: string;
  project_id: string;
  filename: string;
  page_count: number | null;
  status: string;
}

export interface ReportSection {
  section_id: string;
  parent_id: string | null;
  title: string;
  section_number: string | null;
  page_start: number | null;
  page_end: number | null;
  summary: string;
  priority: SectionPriority;
  importance_score: number;
  treatment: ContentTreatment;
  score_explanation: string;
  evidence_chunk_ids: string[];
  mandatory: boolean;
  user_override: boolean;
  user_instructions: string | null;
}

export interface SectionUpdate {
  section_id: string;
  priority?: SectionPriority;
  treatment?: ContentTreatment;
  mandatory?: boolean;
  user_instructions?: string | null;
}

export interface ReportAnalysis {
  document_id: string;
  project_title: string;
  project_domain: string;
  section_count: number;
  analysis_method: string;
  review_required: boolean;
  sections: ReportSection[];
}

export interface Project {
  project_id: string;
  title: string;
  status: string;
  created_at: string;
}

export interface SlidePlanItem {
  slide_number: number;
  title: string;
  objective: string;
  source_section_ids: string[];
  key_messages: string[];
  visual_type: string;
  visual_description: string;
  speaker_notes_objective: string;
  duration_seconds: number;
}

export interface PresentationPlan {
  total_slides: number;
  target_duration_seconds: number;
  slides: SlidePlanItem[];
}

export interface PresentationDraft {
  presentation_id: string;
  project_id: string;
  document_id: string;
  title: string;
  language: string;
  sections: ReportSection[];
  prioritization_approved: boolean;
  plan: PresentationPlan | null;
  plan_approved: boolean;
}
