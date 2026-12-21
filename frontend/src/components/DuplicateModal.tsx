import type { ExistingDocInfo } from "../lib/kmsApi";

interface IdenticalProps {
  type: "identical";
  existingDoc: ExistingDocInfo;
  onKeepExisting: () => void;
  onReupload: () => void;
  onCancel: () => void;
}

interface ModifiedProps {
  type: "modified";
  existingDoc: ExistingDocInfo;
  onKeepExisting: () => void;
  onReplace: () => void;
  onAddNew: () => void;
  onCancel: () => void;
}

type DuplicateModalProps = IdenticalProps | ModifiedProps;

const OVERLAY: React.CSSProperties = {
  position: "fixed", inset: 0, background: "rgba(0,0,0,0.45)",
  display: "flex", alignItems: "center", justifyContent: "center", zIndex: 9999,
};

const MODAL: React.CSSProperties = {
  background: "#fff", borderRadius: 14, padding: "28px 32px",
  width: 440, maxWidth: "90vw",
  boxShadow: "0 8px 40px rgba(0,0,0,0.18)",
};

const BTN_BASE: React.CSSProperties = {
  padding: "9px 18px", borderRadius: 8, fontSize: 14, fontWeight: 600,
  cursor: "pointer", border: "none", flex: 1,
};

export function DuplicateModal(props: DuplicateModalProps) {
  const { existingDoc, onCancel } = props;

  const formattedDate = existingDoc.created_at
    ? new Date(existingDoc.created_at).toLocaleDateString("ko-KR")
    : null;

  return (
    <div style={OVERLAY}>
      <div style={MODAL}>
        {props.type === "identical" ? (
          <>
            <div style={{ fontSize: 20, marginBottom: 4 }}>⚠️ Duplicate file detected</div>
            <p style={{ fontSize: 14, color: "#475569", margin: "0 0 16px" }}>
              The same file is already stored in the KMS.
            </p>
            <div style={{ background: "#f8fafc", borderRadius: 8, padding: "10px 14px", marginBottom: 20, fontSize: 13 }}>
              <div style={{ fontWeight: 600, color: "#1e293b", marginBottom: 4 }}>
                {existingDoc.original_filename ?? "Unknown"}
              </div>
              <div style={{ color: "#64748b" }}>
                Status: {existingDoc.upload_status ?? "-"}
                {formattedDate && ` · ${formattedDate}`}
              </div>
            </div>
            <div style={{ display: "flex", gap: 10 }}>
              <button
                style={{ ...BTN_BASE, background: "#6366f1", color: "#fff" }}
                onClick={props.onKeepExisting}
              >
                View existing document
              </button>
              <button
                style={{ ...BTN_BASE, background: "#f1f5f9", color: "#475569" }}
                onClick={props.onReupload}
              >
                Upload anyway
              </button>
              <button
                style={{ ...BTN_BASE, flex: "0 0 auto", background: "transparent", color: "#94a3b8" }}
                onClick={onCancel}
              >
                Cancel
              </button>
            </div>
          </>
        ) : (
          <>
            <div style={{ fontSize: 20, marginBottom: 4 }}>🔄 Revised version detected</div>
            <p style={{ fontSize: 14, color: "#475569", margin: "0 0 16px" }}>
              A file with the same name but different content was detected.
            </p>
            <div style={{ background: "#f8fafc", borderRadius: 8, padding: "10px 14px", marginBottom: 20, fontSize: 13 }}>
              <div style={{ fontWeight: 600, color: "#1e293b", marginBottom: 4 }}>
                Existing: {existingDoc.original_filename ?? "Unknown"}
              </div>
              <div style={{ color: "#64748b" }}>
                Status: {existingDoc.upload_status ?? "-"}
                {formattedDate && ` · ${formattedDate}`}
              </div>
            </div>
            <div style={{ display: "flex", gap: 10 }}>
              <button
                style={{ ...BTN_BASE, background: "#ef4444", color: "#fff" }}
                onClick={props.onReplace}
              >
                Replace existing version
              </button>
              <button
                style={{ ...BTN_BASE, background: "#6366f1", color: "#fff" }}
                onClick={props.onAddNew}
              >
                Add as a new version
              </button>
              <button
                style={{ ...BTN_BASE, flex: "0 0 auto", background: "transparent", color: "#94a3b8" }}
                onClick={onCancel}
              >
                Cancel
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
