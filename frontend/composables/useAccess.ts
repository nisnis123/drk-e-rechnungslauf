export interface AccessSummary {
  board_name?: string;
  roles: string[];
  permissions: string[];
  finance_org_ids: number[];
  responsible_org_ids?: number[];
  organization_ids: number[];
}

export const useAccess = () => {
  const api = useApi();
  const access = useState<AccessSummary | null>('access', () => null);
  const loading = useState('access-loading', () => false);
  const error = useState('access-error', () => '');
  const can = (permission: string) => access.value?.permissions.includes(permission) === true;
  const load = async () => {
    loading.value = true;
    error.value = '';
    try {
      access.value = await api.get<AccessSummary>('/api/v1/users/me/access');
      return true;
    } catch {
      access.value = null;
      error.value = 'Die Berechtigungen konnten nicht geladen werden.';
      return false;
    } finally {
      loading.value = false;
    }
  };
  const clear = () => { access.value = null; };
  return { access, loading, error, can, load, clear };
};
