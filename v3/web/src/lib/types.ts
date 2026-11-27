// Shapes returned by the FastAPI backend (v3/api.py, auth_routes.py, download_service.py).

export type User = {
  id: number;
  email: string | null;
  email_verified: boolean;
  name: string | null;
  has_password: boolean;
  providers: string[];
};

export type JobStatus = "queued" | "discovering" | "processing" | "completed" | "failed";

export type JobView = {
  job_id: string;
  topic: string;
  status: JobStatus;
  papers_total: number;
  papers_done: number;
  papers_failed: number;
  error: string | null;
  queries: string[];
  created_at?: string;
};

export type Paper = {
  title: string | null;
  authors: string[];
  year: number | null;
  venue: string | null;
  doi: string | null;
  url: string | null;
  found_by: string | null;
  relevance: number | null;
  abstract: string | null;
  status: "pending" | "done" | "failed";
  text_used: "full text" | "abstract" | "none" | null;
  datasets: string[];
  error: string | null;
};

export type DatasetStatus = "PUBLIC" | "RESTRICTED" | "NOT_FOUND" | null;

export type DatasetResult = {
  dataset_id: number;
  name: string;
  downloadable: boolean;
  aliases: string[];
  status: DatasetStatus;
  source: string | null;
  url: string | null;
  papers: { title: string | null; doi: string | null; year: number | null; quote: string | null }[];
};

export type FileTypeSummary = { ext: string; files: number; bytes: number };

export type Preview = {
  dataset_id: number;
  name?: string;
  url?: string | null;
  error?: string;
  request_id?: string;
  expires_at?: string;
  source?: string;
  total_bytes?: number | null;
  size_is_lower_bound?: boolean;
  file_count?: number;
  files?: { name: string; size: number | null }[];
  summary?: {
    by_type: FileTypeSummary[];
    other_types: number;
    largest: { name: string; size: number }[];
    top_level: { name: string; files: number }[];
    data_file_count: number;
  };
  license?: string | null;
  about?: {
    title: string | null;
    description: string | null;
    owner: string | null;
    updated: string | null;
    stats: Record<string, string | number>;
    tags: string[];
  };
  notes?: string[];
  exceeds_limit?: boolean;
  limit_bytes?: number;
};

export type ContactEmail = { email: string; corresponding: boolean; where: "first page" | "paper text" };

export type DatasetContacts = {
  dataset: { id: number; name: string; status: DatasetStatus; url: string | null };
  papers: {
    paper_title: string | null;
    paper_doi: string | null;
    paper_year: number | null;
    quote: string | null;
    emails: ContactEmail[];
    authors: string[];
    access_phrases: string[];
  }[];
};

export type AccessRequestStatus = "draft" | "opened" | "sent";

export type AccessRequest = {
  id: string;
  job_id: string | null;
  dataset_id: number;
  dataset_name: string;
  paper_title: string | null;
  paper_doi: string | null;
  to_email: string | null;
  subject: string;
  body: string;
  status: AccessRequestStatus;
  created_at: string;
  updated_at: string;
  sent_at: string | null;
};

export type DownloadStatus ="previewed" | "confirmed" | "running" | "completed" | "failed" | "cancelled";

export type DownloadView = {
  request_id: string;
  dataset_id: number;
  name: string | null;
  status: DownloadStatus;
  bytes_downloaded: number;
  total_bytes: number | null;
  path: string | null;
  location: string | null;
  error: string | null;
};
