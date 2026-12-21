import { useState, useCallback } from "react";
import type { StagingConcept, DiffSummary, ToastKind } from "@/types/graphPipeline";
import { graphPipelineApi } from "@/lib/graphPipelineApi";
import axios from "axios";

interface UseGraphStagingApprovalOptions {
  sessionId: string | null;
  onToast: (kind: ToastKind, message: string) => void;
}

const COMMIT_POLL_INTERVAL_MS = 1000;
const COMMIT_POLL_MAX_ATTEMPTS = 30;

export function useGraphStagingApproval({ sessionId, onToast }: UseGraphStagingApprovalOptions) {
  const [stagingItems, setStagingItems] = useState<StagingConcept[]>([]);
  const [diff, setDiff]                 = useState<DiffSummary | null>(null);
  const [isLoading, setIsLoading]       = useState(false);

  const fetchStaging = useCallback(async () => {
    if (!sessionId) return;
    try {
      const [stagingRes, diffRes] = await Promise.all([
        graphPipelineApi.getStaging(sessionId),
        graphPipelineApi.getDiff(sessionId),
      ]);
      setStagingItems(stagingRes.data.items);
      setDiff(diffRes.data);
    } catch {
      onToast("error", "Failed to load the staging data.");
    }
  }, [sessionId, onToast]);

  const approveAll = useCallback(async () => {
    if (!sessionId) return;
    setIsLoading(true);
    const snapshot = stagingItems;
    setStagingItems((prev) =>
      prev.map((item) => ({ ...item, state: "APPROVED" as const }))
    );
    try {
      await graphPipelineApi.approveAll(sessionId);
      onToast("success", "All approved");
    } catch (err) {
      setStagingItems(snapshot);
      if (axios.isAxiosError(err) && err.response?.status === 409) {
        onToast("warning", "Another user is processing this. Please try again shortly.");
      } else {
        onToast("error", "Failed to approve.");
      }
    } finally {
      setIsLoading(false);
    }
  }, [sessionId, stagingItems, onToast]);

  const rejectAll = useCallback(async () => {
    if (!sessionId) return;
    setIsLoading(true);
    const snapshot = stagingItems;
    setStagingItems((prev) =>
      prev.map((item) => ({ ...item, state: "REJECTED" as const }))
    );
    try {
      await graphPipelineApi.rejectAll(sessionId);
      onToast("info", "All rejected");
    } catch {
      setStagingItems(snapshot);
      onToast("error", "Failed to reject.");
    } finally {
      setIsLoading(false);
    }
  }, [sessionId, stagingItems, onToast]);

  const approveSingle = useCallback(async (stagingId: number) => {
    const snapshot = stagingItems;
    setStagingItems((prev) =>
      prev.map((item) =>
        item.staging_id === stagingId ? { ...item, state: "APPROVED" as const } : item
      )
    );
    try {
      await graphPipelineApi.approveSingle(stagingId);
      onToast("success", "Concept approved.");
    } catch (err) {
      setStagingItems(snapshot);
      if (axios.isAxiosError(err) && err.response?.status === 409) {
        onToast("warning", "Another user is processing this. Please try again shortly.");
      } else {
        onToast("error", "Failed to approve.");
      }
    }
  }, [stagingItems, onToast]);

  const rejectSingle = useCallback(async (stagingId: number) => {
    const snapshot = stagingItems;
    setStagingItems((prev) =>
      prev.map((item) =>
        item.staging_id === stagingId ? { ...item, state: "REJECTED" as const } : item
      )
    );
    try {
      await graphPipelineApi.rejectSingle(stagingId);
      onToast("info", "Concept rejected.");
    } catch (err) {
      setStagingItems(snapshot);
      if (axios.isAxiosError(err) && err.response?.status === 409) {
        onToast("warning", "Another user is processing this. Please try again shortly.");
      } else {
        onToast("error", "Failed to reject.");
      }
    }
  }, [stagingItems, onToast]);

  const commit = useCallback(async (): Promise<boolean> => {
    if (!sessionId) return false;
    setIsLoading(true);
    try {
      await graphPipelineApi.commit(sessionId);
      for (let attempt = 0; attempt < COMMIT_POLL_MAX_ATTEMPTS; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, COMMIT_POLL_INTERVAL_MS));
        const diffRes = await graphPipelineApi.getDiff(sessionId);
        setDiff(diffRes.data);
        if (diffRes.data.approved === 0) {
          onToast("success", "Saved to the graph.");
          return true;
        }
      }
      onToast("error", "Timed out confirming the final save.");
      return false;
    } catch {
      onToast("error", "The final save failed.");
      return false;
    } finally {
      setIsLoading(false);
    }
  }, [sessionId, onToast]);

  return {
    stagingItems,
    diff,
    isLoading,
    fetchStaging,
    approveAll,
    rejectAll,
    approveSingle,
    rejectSingle,
    commit,
  };
}
