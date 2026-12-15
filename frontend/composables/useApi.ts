// composables/useApi.ts
import { $fetch, FetchError } from "ofetch";
import { supportReference } from "~/utils/supportReference";
 
export interface ApiError {
  message: string;
  statusCode: number;
  data?: unknown;
}
 
export class ApiClient {
  private baseURL: string;
  private fetcher: <T>(url: string, options: Record<string, unknown>) => Promise<T>;
 
  constructor(baseURL: string, fetcher: ApiClient['fetcher'] = $fetch) {
    this.baseURL = baseURL;
    this.fetcher = fetcher;
  }
 
  public getBaseURL(): string {
    return this.baseURL;
  }
 
  private getHeaders() {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    return headers;
  }
 
  async get<T>(url: string, params?: Record<string, unknown>): Promise<T> {
    return this.request<T>("GET", url, undefined, params);
  }
 
  async post<T>(url: string, data?: unknown, headers?: Record<string, string>): Promise<T> {
    return this.request<T>("POST", url, data, undefined, headers);
  }
 
  async put<T>(url: string, data?: unknown, headers?: Record<string, string>): Promise<T> {
    return this.request<T>("PUT", url, data, undefined, headers);
  }
 
  async patch<T>(url: string, data?: unknown, headers?: Record<string, string>): Promise<T> {
    return this.request<T>("PATCH", url, data, undefined, headers);
  }
 
  async delete<T>(url: string, headers?: Record<string, string>): Promise<T> {
    return this.request<T>("DELETE", url, undefined, undefined, headers);
  }
 
  private async request<T>(
    method: string,
    url: string,
    data?: unknown,
    params?: Record<string, unknown>,
    headers?: Record<string, string>
  ): Promise<T> {
 
    try {
      const options: Record<string, unknown> = {
        method,
        headers: { ...this.getHeaders(), ...headers },
        baseURL: this.baseURL,
      };
      if (data !== undefined) options.body = data;
      if (params !== undefined) options.params = params;
      return await this.fetcher<T>(url, options);
    } catch (error) {
      if (error instanceof FetchError) {
        const payload: unknown = error.data;
        const detail = payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : undefined;
        const message = payload && typeof payload === 'object' && 'message' in payload ? payload.message : undefined;
        throw {
          message: (typeof detail === "string" ? detail : typeof message === "string" ? message : error.message || "API Error") + supportReference(error),
          statusCode: error.status || 500,
          data: error.data,
        } as ApiError;
      }
      throw error;
    }
  }
}

// Composable-Funktion für die Nutzung in Vue-Komponenten
export const useApi = () => {
  const nuxtApp = useNuxtApp();
  return nuxtApp.$api as ApiClient;
};
