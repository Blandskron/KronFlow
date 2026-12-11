/** Campaign and channel domain models (operational `/campaigns`, `/channels` API). */
export interface ChannelConnection {
  id: number;
  channel: string;
  provider: string;
  sender_address: string;
  display_name: string;
  status: string;
  verified: boolean;
  sandbox_only: boolean;
  credential_version: number;
}

export interface CampaignTemplateResult {
  template_id: number;
  template_version_id: number;
  name: string;
  channel: string;
  status: string;
}

export interface CampaignSummary {
  id: number;
  name: string;
  channel: string;
  purpose: string;
  status: string;
  version: number;
  recipient_counts: Record<string, number>;
}

export interface DispatchStubResult {
  claimed: number;
  accepted: number;
  suppressed: number;
  skipped_paused: number;
}

export interface CampaignAudiencePreview {
  campaign_id: number;
  channel: string;
  purpose: string;
  total_candidates: number;
  eligible_count: number;
  excluded_count: number;
  excluded_by_reason: Record<string, number>;
  sample_eligible: { contact_point_id: number; client_id: number; destination: string }[];
}
