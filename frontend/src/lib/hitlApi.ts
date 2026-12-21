import axios, { type InternalAxiosRequestConfig } from "axios";
import type { ApproveRequest, HitlQueuePageResponse, RejectRequest, ReprocessRequest } from "../types/kms";

// Client for m0 only — /hitl/* requests are routed through the vite proxy → m0:8002
const m0Client = axios.create({ baseURL: "" });
m0Client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = localStorage.getItem("access_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

export interface CategorySuggestion {
  suggested: string[];
  reasoning: string;
  alternatives: string[];
}

function extractDetail(error: unknown, fallback: string): Error {
  const detail = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail;
  return new Error(typeof detail === "string" ? detail : fallback);
}

const reviewerConfig = (role = "senior") => ({
  headers: { "X-Reviewer-Role": role },
});

export async function suggestCategory(queueId: string): Promise<CategorySuggestion> {
  try {
    const { data } = await m0Client.get<CategorySuggestion>(`/hitl/queue/${queueId}/suggest-category`);
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to load the category suggestion");
  }
}

export async function applyCategory(
  queueId: string,
  category: string,
  description = "",
): Promise<{ status: string; message: string }> {
  try {
    const { data } = await m0Client.post<{ status: string; message: string }>(
      `/hitl/queue/${queueId}/apply-category`,
      { category, description, reviewer_id: "admin" },
      reviewerConfig(),
    );
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to apply the category");
  }
}

export async function listHitlQueue(
  status: "pending" | "approved" | "rejected" | "reprocessing" = "pending",
  limit = 20,
  offset = 0,
): Promise<HitlQueuePageResponse> {
  try {
    const { data } = await m0Client.get<HitlQueuePageResponse>("/hitl/queue", {
      params: { status, limit, offset },
    });
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to load the HITL queue");
  }
}

export async function approveHitl(
  queueId: string,
  body: ApproveRequest,
): Promise<{ status: string; message: string }> {
  try {
    const { data } = await m0Client.post<{ status: string; message: string }>(
      `/hitl/queue/${queueId}/approve`,
      body,
      reviewerConfig(),
    );
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to approve");
  }
}

export async function rejectHitl(
  queueId: string,
  body: RejectRequest,
): Promise<{ status: string; message: string }> {
  try {
    const { data } = await m0Client.post<{ status: string; message: string }>(
      `/hitl/queue/${queueId}/reject`,
      body,
      reviewerConfig(),
    );
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to reject");
  }
}

export async function getHitlMarkdown(queueId: string): Promise<{ markdown: string; path: string }> {
  try {
    const { data } = await m0Client.get<{ markdown: string; path: string }>(
      `/hitl/queue/${queueId}/markdown`,
    );
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to load Markdown");
  }
}

export async function reprocessHitl(
  queueId: string,
  body: ReprocessRequest,
): Promise<{ status: string; message: string; doc_id: string }> {
  try {
    const { data } = await m0Client.post<{ status: string; message: string; doc_id: string }>(
      `/hitl/queue/${queueId}/reprocess`,
      body,
      reviewerConfig(),
    );
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to reprocess");
  }
}

export interface PageImage {
  page: number;
  url: string;
}

export async function getPageImages(queueId: string): Promise<PageImage[]> {
  try {
    const { data } = await m0Client.get<PageImage[]>(
      `/hitl/queue/${queueId}/page-images`,
    );
    return data;
  } catch (e) {
    throw extractDetail(e, "Failed to load page images");
  }
}
