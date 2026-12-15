export interface ProvisioningConfig {
  revision: number; provider_kind: 'microsoft' | 'keycloak'; provider_label: string;
  provider_revision: string; scim_url: string; current_user_id: number; credentials: ProvisioningCredential[];
}
export interface ProvisioningCredential {
  id: string; label: string; created_at: string; expires_at: string;
  last_used_at: string | null; revoked_at: string | null; expired: boolean;
}
export const useProvisioningAdmin = () => {
  const config = ref<ProvisioningConfig | null>(null);
  const busy = ref(false);
  const error = ref('');
  const message = ref('');
  const base = '/api/v1/admin/provisioning';
  const loadConfig = async () => { config.value = await $fetch<ProvisioningConfig>(base); };
  const explain = (e: unknown) => {
    const detail = (e as { data?: { detail?: unknown } }).data?.detail;
    error.value = typeof detail === 'string' ? detail : 'Die Anfrage konnte nicht verarbeitet werden. Bitte neu laden und erneut versuchen.';
  };
  const perform = async (work: () => Promise<void>) => {
    busy.value = true; error.value = ''; message.value = '';
    try { await work(); } catch (e) { explain(e); } finally { busy.value = false; }
  };
  const date = (value: string | null) => value ? new Date(value.endsWith('Z') ? value : value + 'Z').toLocaleString('de-DE') : 'Noch nicht verwendet';
  return { config, busy, error, message, base, loadConfig, perform, date };
};
