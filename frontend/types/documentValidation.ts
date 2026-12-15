export interface DocumentValidationReport {
  status: 'gueltig' | 'ungueltig' | 'nicht_unterstuetzt' | 'fehler';
  engine?: string;
  engine_version?: string;
  rules_version?: string;
  checked_at?: string;
  scope?: 'xml' | 'hybrid_pdf';
  profile?: string;
  partial_profile?: boolean;
  xml_valid?: boolean | null;
  pdfa_valid?: boolean | null;
  pdfa_flavour?: string | null;
  input_sha256?: string;
  embedded_xml_report?: DocumentValidationReport | null;
  issues: Array<{ severity: string; code: string; message: string; location?: string }>;
  issue_count?: number;
  issues_truncated?: boolean;
}
