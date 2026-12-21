/**
 * API client for the m4 service (port 8005) only — separate from apiClient (api-core only, do not use here) (FRONTEND_SPEC Section 0).
 */

import axios from "axios";

const M4_BASE = import.meta.env.VITE_M4_URL ?? "http://localhost:8005";

export const m4Api = axios.create({
  baseURL: M4_BASE,
  headers: { "Content-Type": "application/json" },
});

m4Api.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});
