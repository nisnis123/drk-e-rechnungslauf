import { useNuxtApp } from '#app';
import type { ApiClient } from '~/composables/useApi';

export interface OrgUnitCreate {
  name: string;
  description?: string;
  voted?: boolean;
  notes?: string;
  parent_id?: number | null;
}

export interface OrgUnitUpdate {
  name?: string;
  description?: string;
  notes?: string;
  parent_id?: number | null;
  voted?: boolean;
}

export interface OrgUnit {
  id: number;
  name: string;
  description?: string;
  created_at: string;
  updated_at: string;
  voted?: boolean;
  notes?: string;
  parent_id?: number | null;
  full_path: string;
  is_archived?: boolean; // Backend field name
}

export interface OrgUnitTree extends OrgUnit {
  children: OrgUnitTree[];
}

export interface OrgUnitList {
  total: number;
  items: OrgUnit[];
  page: number;
  page_size: number;
  pages: number;
}

export interface UserOrgUnitAssignmentEntry {
  user_id: number;
  responsible: boolean;
  valid_from?: string | null;
  valid_until?: string | null;
}

export interface UserOrgUnitAssignmentRequest {
  assignments: UserOrgUnitAssignmentEntry[];
}

export interface UserOrgUnitRemoveRequest {
  user_ids: number[];
}

export interface UserIdResponsible {
  user_id: number;
  responsible: boolean;
  valid_from?: string | null;
  valid_until?: string | null;
  first_name: string;
  last_name: string;
}

export const useOrgUnitService = () => {
  const nuxtApp = useNuxtApp();
  const api = nuxtApp.$api as ApiClient;


  const getOrgUnits = async (
    page: number = 1,
    page_size: number = 10,
    parent_id?: number,
    search?: string,
    include_children: boolean = false,
    include_archived: boolean = false
  ): Promise<OrgUnitList> => {
    const params: Record<string, unknown> = {
      page,
      page_size,
      include_children,
    };

    if (parent_id !== undefined) params.filter_parent_id = parent_id;
    if (search !== undefined) params.search = search;
    if (include_archived !== undefined) params.is_archived = include_archived ? undefined : false;

    return await api.get<OrgUnitList>("/api/v1/org-units/", params);
  };

  const getOrgUnitsTree = async (include_archived: boolean = false): Promise<OrgUnitTree[]> => {
    const params: Record<string, unknown> = {
      include_archived
    };
    return await api.get<OrgUnitTree[]>("/api/v1/org-units/tree", params);
  };

  const getOrgUnit = async (id: number): Promise<OrgUnit> => {
    return await api.get<OrgUnit>(`/api/v1/org-units/${id}`);
  };

  const createOrgUnit = async (orgUnit: OrgUnitCreate): Promise<OrgUnit> => {
    return await api.post<OrgUnit>("/api/v1/org-units/", orgUnit);
  };

  const updateOrgUnit = async (
    id: number,
    orgUnit: OrgUnitUpdate
  ): Promise<OrgUnit> => {
    return await api.put<OrgUnit>(`/api/v1/org-units/${id}`, orgUnit);
  };

  const deleteOrgUnit = async (
    id: number,
    reassign_children?: number
  ): Promise<void> => {
    const params: Record<string, unknown> = {};
    if (reassign_children !== undefined)
      params.reassign_children = reassign_children;

    await api.delete<unknown>(`/api/v1/org-units/${id}`);
  };

  const addUsersToOrgUnit = async (
    id: number,
    assignment: UserOrgUnitAssignmentRequest
  ): Promise<{ status: string }> => {
    return await api.post<{ status: string }>(
      `/api/v1/org-units/${id}/add-users`,
      assignment
    );
  };

  const removeUsersFromOrgUnit = async (
    id: number,
    request: UserOrgUnitRemoveRequest
  ): Promise<void> => {
    await api.post<unknown>(
      `/api/v1/org-units/${id}/remove-users`,
      request
    );
  };

  const getUserAssignments = async (
    id: number
  ): Promise<UserIdResponsible[]> => {
    return await api.get<UserIdResponsible[]>(
      `/api/v1/org-units/${id}/user-assignments`
    );
  };

  // Archive a organizational unit
  const archiveOrgUnit = async (
    id: number,
    shouldArchive: boolean = true
  ): Promise<OrgUnit> => {
    if (shouldArchive) {
      return await api.patch<OrgUnit>(`/api/v1/org-units/${id}/archive`, {});
    } else {
      return await api.patch<OrgUnit>(`/api/v1/org-units/${id}/reactivate`, {});
    }
  };

  return {
    getOrgUnits,
    getOrgUnitsTree,
    getOrgUnit,
    createOrgUnit,
    updateOrgUnit,
    deleteOrgUnit,
    addUsersToOrgUnit,
    removeUsersFromOrgUnit,
    getUserAssignments,
    archiveOrgUnit,
  };
};
