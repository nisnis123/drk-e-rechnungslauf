import type { AccessSummary } from './useAccess';

interface SessionUser {
  id: string; username: string; email: string | null;
  firstName: string | null; lastName: string | null;
}
interface AuthStatus {
  configured: boolean; setup_available: boolean;
  provider: { kind: string; label: string; revision: string } | null;
}

export const useAuth = () => {
  const accessControl = useAccess();
  const state = useState<{ user: SessionUser | null; checkedAt: number; providerKind: string | null }>('session',
    () => ({ user: null, checkedAt: 0, providerKind: null }));
  const initAuth = async (force = false): Promise<boolean> => {
    if (import.meta.server) return false;
    if (!force && Date.now() - state.value.checkedAt < 30_000) return !!state.value.user;
    try {
      const session = await $fetch<{ user: SessionUser; access: AccessSummary; provider_kind: string }>('/api/v1/auth/session');
      state.value = { user: session.user, checkedAt: Date.now(), providerKind: session.provider_kind };
      accessControl.access.value = session.access;
      return true;
    } catch {
      state.value = { user: null, checkedAt: Date.now(), providerKind: null };
      accessControl.clear();
      return false;
    }
  };
  const login = async (returnTo = '/startseite') => {
    const status = await $fetch<AuthStatus>('/api/v1/auth/status');
    if (!status.provider) { await navigateTo('/einrichtung'); return; }
    const result = await $fetch<{ url: string }>('/api/v1/auth/begin', {
      method: 'POST', body: { purpose: 'login', provider_revision: status.provider.revision, return_to: returnTo },
    });
    window.location.assign(result.url);
  };
  const logout = async (redirect = true) => {
    await $fetch('/api/v1/auth/logout', { method: 'POST' });
    try { sessionStorage.removeItem('bank-import:v1'); } catch { /* Storage may be disabled. */ }
    state.value = { user: null, checkedAt: Date.now(), providerKind: null };
    accessControl.clear();
    if (redirect) await navigateTo('/login');
  };
  const checkRole = async (role: string) => accessControl.access.value?.roles.includes(role) === true;
  return {
    isAuthenticated: computed(() => !!state.value.user),
    providerKind: computed(() => state.value.providerKind),
    user: computed(() => state.value.user ? { ...state.value.user,
      fullName: [state.value.user.firstName, state.value.user.lastName].filter(Boolean).join(' ') } : null),
    checkAuth: () => !!state.value.user, initAuth, login, logout, checkRole,
    hasAnyRole: async (roles: string[]) => roles.some(role => accessControl.access.value?.roles.includes(role)),
    getUserRoles: async () => accessControl.access.value?.roles || [],
  };
};
