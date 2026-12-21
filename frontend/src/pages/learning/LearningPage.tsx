/**
 * Learning page — shows the "start learning" modal automatically on entry (T9, FRONTEND_SPEC Section 1).
 */

import axios from "axios";
import { useState } from "react";

import LearningCard from "./components/LearningCard"; // [REVIEW] import added in Slice 3 (absent at the end of Slice 2)
import LearningModal from "./components/LearningModal";
import { useLearningApi } from "./hooks/useLearningApi";

type StartError = "not_found" | "other" | null;

export default function LearningPage() {
  const [modalOpen, setModalOpen] = useState(true);
  const [loading, setLoading] = useState(false);
  const [startError, setStartError] = useState<StartError>(null);
  const [dismissed, setDismissed] = useState(false);
  const { issues, start } = useLearningApi();

  const handleCancel = () => {
    setModalOpen(false);
    setDismissed(true);
  }; // [REVIEW] changed — at the end of Slice 2 this was `const { start } = ...` and issues was not subscribed to

  const handleConfirm = async () => {
    setModalOpen(false);
    setLoading(true);
    setStartError(null);
    try {
      await start();
    } catch (err) {
      // FRONTEND_SPEC Section 8 — 404 (no PR) shows a guidance screen, anything else (network/500 etc.) a generic error message
      setStartError(axios.isAxiosError(err) && err.response?.status === 404 ? "not_found" : "other");
    } finally {
      setLoading(false); // [REVIEW] added in Slice 3 — hides the loading text once the cards arrive (absent in Slice 2)
    }
  };

  return (
    <>
      <LearningModal open={modalOpen} onConfirm={handleConfirm} onCancel={handleCancel} />
      {/* [REVIEW] changed — at the end of Slice 2 this was the single line `{loading && <p>...}`. Added a condition that hides the loading text once issues arrive */}
      {loading && !issues && <p>Generating your learning cards...</p>}
      {dismissed && (
        <div className="flex flex-col items-center justify-center gap-1 p-12 text-center text-notion-text-secondary">
          <p>You can start learning whenever you feel ready</p>
          <p>Refresh the page to see this prompt again at any time</p>
        </div>
      )}
      {startError === "not_found" && (
        <div className="flex flex-col items-center justify-center gap-2 p-12 text-center text-notion-text-secondary">
          <p className="text-lg font-medium text-notion-text">📋 No PRs submitted yet</p>
          <p>
            When you submit a PR, a code review runs automatically
            <br />
            and personalized learning cards are created.
          </p>
        </div>
      )}
      {startError === "other" && (
        <div className="flex flex-col items-center justify-center gap-1 p-12 text-center text-notion-text-secondary">
          <p>Something went wrong while loading your learning cards</p>
          <p>Please try again shortly</p>
        </div>
      )}
      {/* [REVIEW] new block — Slice 3 (there was no card rendering code at the end of Slice 2) */}
      {issues && issues.length > 0 && issues.every((issue) => issue.plan.status === "failed") && (
        <div className="flex flex-col items-center justify-center gap-1 p-12 text-center text-notion-text-secondary">
          <p>Something went wrong while generating the cards</p>
          <p>Please try again shortly</p>
        </div>
      )}
      {issues && issues.length > 0 && !issues.every((issue) => issue.plan.status === "failed") && (
        <div className="space-y-4 p-6">
          {issues.map((issue) => (
            <LearningCard key={issue.id} issue={issue} />
          ))}
        </div>
      )}
      {issues && issues.length === 0 && (
        <div className="flex flex-col items-center justify-center gap-3 p-12 text-center text-notion-text-secondary">
          <p className="text-lg font-medium text-notion-text">No issues to learn from yet</p>
          <p>The PR review may still be running, or no issues were found</p>
          <button
            type="button"
            onClick={handleConfirm}
            className="px-5 py-2 rounded-lg text-sm font-medium text-notion-text border border-notion-border hover:bg-notion-bg-secondary transition-colors"
          >
            Check again
          </button>
        </div>
      )}
    </>
  );
}
