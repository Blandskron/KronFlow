/** Contact domain models (operational `/contacts` API). */
export interface Contact {
  id: number;
  full_name: string;
  email: string | null;
  phone: string | null;
  source: string;
  created_at: string;
}

export interface ContactDetail extends Contact {
  normalized_email?: string | null;
  normalized_phone?: string | null;
}

export interface ContactPoints { email: string | null; phone: string | null; }
export interface ContactDraft extends ContactPoints { full_name: string; request_id: string; }

export interface ConsentEvidenceItem {
  id: number;
  kind: 'decision' | 'prior_withdrawal';
  accepted: boolean | null;
  effective_at: string | null;
  recorded_at: string;
  policy_version: string | null;
  source: 'whatsapp_message' | 'operational' | null;
}

export interface ContactConsent {
  channel: 'whatsapp';
  state: 'unlinked' | 'unrecorded' | 'granted' | 'not_granted';
  decision_at: string | null;
  authorized_from: string | null;
  policy_version: string | null;
  items: ConsentEvidenceItem[];
  next_before_id: number | null;
}

export interface ContactMergeResult {
  source_contact_id: number;
  target_contact_id: number;
  leads_moved: number;
  opportunities_moved: number;
  contact_points_moved: number;
  suppressions_moved: number;
}
