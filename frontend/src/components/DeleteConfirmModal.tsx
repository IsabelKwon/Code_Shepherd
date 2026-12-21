import React from "react";

interface Props {
  isOpen: boolean;
  docTitle: string;
  onConfirm: () => void;
  onCancel: () => void;
  loading?: boolean;
}

export function DeleteConfirmModal({ isOpen, docTitle, onConfirm, onCancel, loading }: Props) {
  if (!isOpen) return null;

  return (
    <div style={{
      position: "fixed", inset: 0, zIndex: 1000,
      background: "rgba(0,0,0,0.45)",
      display: "flex", alignItems: "center", justifyContent: "center",
    }}>
      <div style={{
        background: "#fff", borderRadius: 12, padding: "28px 32px",
        width: 420, boxShadow: "0 8px 32px rgba(0,0,0,0.18)",
        display: "flex", flexDirection: "column", gap: 16,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 22 }}>🗑️</span>
          <span style={{ fontSize: 16, fontWeight: 700, color: "#1e293b" }}>Delete Document</span>
        </div>

        <div style={{ fontSize: 14, color: "#475569", lineHeight: 1.6 }}>
          Delete <strong style={{ color: "#1e293b" }}>{docTitle}</strong>?
        </div>

        <div style={{
          padding: "10px 14px", borderRadius: 8,
          background: "#fef2f2", border: "1px solid #fca5a5",
          fontSize: 12, color: "#b91c1c", lineHeight: 1.6,
        }}>
          This cannot be undone. The document is permanently deleted from PostgreSQL, pgVector, Neo4j and GCS.
        </div>

        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 4 }}>
          <button
            onClick={onCancel}
            disabled={loading}
            style={{
              padding: "8px 20px", borderRadius: 8, fontSize: 14, fontWeight: 500,
              border: "1px solid #e2e8f0", background: "#f8fafc",
              color: "#475569", cursor: loading ? "not-allowed" : "pointer",
            }}
          >Cancel</button>
          <button
            onClick={onConfirm}
            disabled={loading}
            style={{
              padding: "8px 20px", borderRadius: 8, fontSize: 14, fontWeight: 600,
              border: "none", background: loading ? "#fca5a5" : "#ef4444",
              color: "#fff", cursor: loading ? "not-allowed" : "pointer",
              minWidth: 72,
            }}
          >{loading ? "Deleting..." : "Delete"}</button>
        </div>
      </div>
    </div>
  );
}
