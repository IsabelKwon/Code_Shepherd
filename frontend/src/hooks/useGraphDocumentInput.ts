import { useState, useCallback } from "react";
import type { ToastKind } from "@/types/graphPipeline";
import { graphPipelineApi } from "@/lib/graphPipelineApi";

interface UseGraphDocumentInputOptions {
  onToast: (kind: ToastKind, message: string) => void;
  onPipelineStarted: (sessionId: string, docId: string) => void;
  onDuplicateDetected: (url: string) => void;
}

export function useGraphDocumentInput({
  onToast,
  onPipelineStarted,
  onDuplicateDetected,
}: UseGraphDocumentInputOptions) {
  const [url, setUrl]           = useState("");
  const [isChecking, setIsChecking] = useState(false);

  const isValidUrl = useCallback((value: string): boolean => {
    try {
      new URL(value);
      return true;
    } catch {
      return false;
    }
  }, []);

  const handleSubmit = useCallback(async () => {
    if (!isValidUrl(url)) {
      onToast("error", "Enter a valid URL.");
      return;
    }

    setIsChecking(true);
    try {
      const dupRes = await graphPipelineApi.checkDuplicate(url);
      if (dupRes.data.is_duplicate) {
        onDuplicateDetected(url);
        return;
      }

      const docId = dupRes.data.doc_id ?? url;
      const trigRes = await graphPipelineApi.triggerPipeline(docId);
      onToast("info", "Starting the pipeline...");
      onPipelineStarted(trigRes.data.session_id, docId);
    } catch {
      onToast("error", "Failed to start the pipeline.");
    } finally {
      setIsChecking(false);
    }
  }, [url, isValidUrl, onToast, onPipelineStarted, onDuplicateDetected]);

  return { url, setUrl, isChecking, handleSubmit };
}
