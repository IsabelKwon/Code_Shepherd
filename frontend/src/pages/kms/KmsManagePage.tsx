import { useCallback, useEffect, useRef, useState } from "react";
import { DocumentUpload } from "../../components/DocumentUpload";
import { HitlQueue } from "../../components/HitlQueue";
import { PipelineFlow } from "../../components/PipelineFlow";
import { DocumentAnalyzer } from "../../components/DocumentAnalyzer";
import { DocStatusPanel } from "../../components/DocStatusPanel";
import { DocUsagePanel } from "../../components/DocUsagePanel";
import { getDocDetails, listDocuments } from "../../lib/kmsApi";
import type { DocDetailsResponse, DocListItem } from "../../types/kms";

type Tab = "upload" | "pipeline" | "analyzer" | "hitl" | "stored";
type DetailTab = "status" | "usage";

const STATUS_LABEL: Record<string, string> = {
  stored:         "Stored",
  stored_partial: "Stored (Neo4j partially failed)",
};
const STATUS_COLOR: Record<string, string> = {
  stored:         "#22c55e",
  stored_partial: "#84cc16",
};

// ── KPI Card ──────────────────────────────────────────────────────────────────
function KpiCard({
  label, value, sub, color = "#6366f1", loading,
}: {
  label: string; value: number | string; sub?: string; color?: string; loading?: boolean;
}) {
  return (
    <div style={{
      flex: 1, minWidth: 0, padding: "14px 18px", borderRadius: 10,
      background: "#fff", border: "1px solid #e2e8f0",
      boxShadow: "0 1px 4px rgba(0,0,0,0.04)",
    }}>
      <div style={{ fontSize: 11, color: "#64748b", fontWeight: 600, letterSpacing: "0.04em", textTransform: "uppercase", marginBottom: 6 }}>
        {label}
      </div>
      <div style={{ fontSize: 26, fontWeight: 700, color: loading ? "#e2e8f0" : color, lineHeight: 1 }}>
        {loading ? "—" : value}
      </div>
      {sub && <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 4 }}>{sub}</div>}
    </div>
  );
}

// ── Tab Button ────────────────────────────────────────────────────────────────
function TabBtn({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      style={{
        padding: "10px 20px", fontSize: 14,
        fontWeight: active ? 700 : 500,
        color: active ? "#6366f1" : "#64748b",
        background: "none", border: "none",
        borderBottom: active ? "2px solid #6366f1" : "2px solid transparent",
        marginBottom: -2, cursor: "pointer", transition: "all 0.15s", whiteSpace: "nowrap",
      }}
    >
      {children}
    </button>
  );
}

// ── Right-panel sub-components ────────────────────────────────────────────────
function InfoRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div style={{ display: "flex", gap: 10, marginBottom: 8 }}>
      <span style={{ fontSize: 11, color: "#64748b", minWidth: 72, paddingTop: 2 }}>{label}</span>
      <span style={{
        fontSize: 12, color: "#334155", wordBreak: "break-all",
        fontFamily: mono ? "monospace" : undefined,
      }}>{value}</span>
    </div>
  );
}

function DocInfoPanel({ doc, details }: { doc: DocListItem; details: DocDetailsResponse | null }) {
  const traceId = details?.agent_traces?.[0]?.trace_id;
  return (
    <div>
      <InfoRow label="Doc ID"  value={doc.doc_id}  mono />
      {traceId         && <InfoRow label="Trace ID" value={traceId} mono />}
      {doc.title       && <InfoRow label="Title"     value={doc.title} />}
      {doc.file_type   && <InfoRow label="Format"     value={doc.file_type.toUpperCase()} />}
      {doc.category    && <InfoRow label="Category"  value={doc.category} />}
      {doc.doc_complexity && <InfoRow label="Complexity" value={doc.doc_complexity} />}
      <InfoRow label="Neo4j" value={doc.neo4j_synced == null ? "—" : doc.neo4j_synced ? "✓ Synced" : "✗ Not synced"} />
      <InfoRow label="Status"  value={STATUS_LABEL[doc.status] ?? doc.status} />
      {doc.created_at && <InfoRow label="Created" value={new Date(doc.created_at).toLocaleString("en-CA")} />}
      {details && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid #f1f5f9" }}>
          <div style={{ fontSize: 11, fontWeight: 600, color: "#64748b", marginBottom: 6 }}>Storage path</div>
          <div style={{ fontSize: 11, color: "#94a3b8", fontFamily: "monospace" }}>
            gcs://kms-bucket/{doc.doc_id}/
          </div>
        </div>
      )}
    </div>
  );
}


// ── StoredDocsList ─────────────────────────────────────────────────────────────
const STORED_PAGE = 20;

function StoredDocsList({ highlightDocId }: { highlightDocId?: string | null }) {
  const [docs, setDocs]         = useState<DocListItem[]>([]);
  const [total, setTotal]       = useState(0);
  const [offset, setOffset]     = useState(0);
  const [loading, setLoading]   = useState(false);
  const [error, setError]       = useState<string | null>(null);
  const [kpi, setKpi]           = useState({ total: 0, neo4j: 0, partial: 0, loading: true });

  // right panel
  const [selected, setSelected]         = useState<DocListItem | null>(null);
  const [details, setDetails]           = useState<DocDetailsResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailTab, setDetailTab]       = useState<DetailTab>("status");

  const allDocsRef = useRef<DocListItem[]>([]);

  const load = useCallback(async (pageOffset = 0) => {
    setLoading(true);
    setError(null);
    try {
      // Load everything, then slice on the client — fetching 20 of each status with the same offset
      // showed up to 40 items per page (a bug), so collect all with limit=10000 and then slice
      const [storedRes, partialRes] = await Promise.all([
        listDocuments("stored",         10000, 0),
        listDocuments("stored_partial", 10000, 0),
      ]);
      const allDocs = [...storedRes.docs, ...partialRes.docs].sort(
        (a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""),
      );
      allDocsRef.current = allDocs;
      const totalCount = storedRes.total + partialRes.total;
      setDocs(allDocs.slice(pageOffset, pageOffset + STORED_PAGE));
      setTotal(totalCount);
      setOffset(pageOffset);
      setKpi({
        total:   totalCount,
        neo4j:   allDocs.filter(d => d.neo4j_synced === true).length,
        partial: partialRes.total,
        loading: false,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
      setKpi(k => ({ ...k, loading: false }));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(0); }, [load]);

  useEffect(() => {
    if (!highlightDocId || loading) return;
    const all = allDocsRef.current;
    const idx = all.findIndex(d => d.doc_id === highlightDocId);
    if (idx === -1) return;
    const pageOffset = Math.floor(idx / STORED_PAGE) * STORED_PAGE;
    setDocs(all.slice(pageOffset, pageOffset + STORED_PAGE));
    setOffset(pageOffset);
    const doc = all[idx];
    setSelected(doc);
    setDetailTab("status");
    setDetails(null);
    setDetailLoading(true);
    void getDocDetails(doc.doc_id)
      .then(d => setDetails(d))
      .catch(() => setDetails(null))
      .finally(() => setDetailLoading(false));
  }, [highlightDocId, loading]);

  const handleRowClick = useCallback(async (doc: DocListItem) => {
    setSelected(doc);
    setDetailTab("status");
    if (details?.doc_id === doc.doc_id) return;
    setDetails(null);
    setDetailLoading(true);
    try {
      const d = await getDocDetails(doc.doc_id);
      setDetails(d);
    } catch {
      setDetails(null);
    } finally {
      setDetailLoading(false);
    }
  }, [details]);

  const hasPrev = offset > 0;
  const hasNext = offset + STORED_PAGE < total;

  const DETAIL_TABS: { key: DetailTab; label: string }[] = [
    { key: "status", label: "Documents" },
    { key: "usage",  label: "Usage & Related" },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* KPI Row */}
      <div style={{ display: "flex", gap: 12 }}>
        <KpiCard label="All documents"     value={kpi.total}   color="#6366f1" loading={kpi.loading} />
        <KpiCard label="Neo4j synced"   value={kpi.neo4j}   sub="Current page" color="#22c55e" loading={kpi.loading} />
        <KpiCard label="pgVector synced" value={kpi.total}   sub="All stored" color="#3b82f6" loading={kpi.loading} />
        <KpiCard label="Partially stored"     value={kpi.partial} sub="Not in Neo4j"  color="#f59e0b" loading={kpi.loading} />
      </div>

      {error && (
        <div style={{ padding: "10px 14px", borderRadius: 8, background: "#fef2f2", border: "1px solid #fca5a5", color: "#dc2626", fontSize: 14 }}>
          ⚠️ {error}
        </div>
      )}

      {/* Split: table + detail panel */}
      <div style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
        {/* Table */}
        <div style={{
          flex: 1, minWidth: 0, background: "#fff", borderRadius: 12,
          border: "1px solid #e2e8f0", overflow: "hidden",
        }}>
          {/* Table header */}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "14px 16px", borderBottom: "1px solid #f1f5f9" }}>
            <span style={{ fontSize: 14, fontWeight: 700, color: "#1e293b" }}>Stored Documents</span>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <span style={{ fontSize: 12, color: "#94a3b8" }}>{total} total</span>
              <button onClick={() => void load(offset)} style={btnSt.refresh} disabled={loading}>↻</button>
            </div>
          </div>

          {/* Table body */}
          {loading && docs.length === 0 ? (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>Loading...</div>
          ) : docs.length === 0 ? (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>No stored documents.</div>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead>
                  <tr style={{ background: "#f8fafc" }}>
                    {["Document", "Format", "Category", "Complexity", "Neo4j", "Status", "Created"].map((h) => (
                      <th key={h} style={{ padding: "10px 12px", textAlign: "left", borderBottom: "1px solid #e2e8f0", fontWeight: 600, color: "#475569", fontSize: 12, whiteSpace: "nowrap" }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {docs.map((doc) => {
                    const isSelected = selected?.doc_id === doc.doc_id;
                    return (
                      <tr
                        key={doc.doc_id}
                        onClick={() => void handleRowClick(doc)}
                        style={{
                          borderBottom: "1px solid #f1f5f9",
                          cursor: "pointer",
                          background: isSelected ? "#eff6ff" : "transparent",
                          transition: "background 0.1s",
                        }}
                        onMouseEnter={e => { if (!isSelected) (e.currentTarget as HTMLElement).style.background = "#f8fafc"; }}
                        onMouseLeave={e => { if (!isSelected) (e.currentTarget as HTMLElement).style.background = "transparent"; }}
                      >
                        <td style={{ padding: "10px 12px", color: "#1e293b", maxWidth: 240, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: 500 }}>
                          {doc.title ?? doc.doc_id.slice(0, 16) + "…"}
                        </td>
                        <td style={{ padding: "10px 12px", color: "#64748b" }}>{doc.file_type ?? "-"}</td>
                        <td style={{ padding: "10px 12px", color: "#475569" }}>{doc.category ?? "-"}</td>
                        <td style={{ padding: "10px 12px" }}>
                          {doc.doc_complexity ? (
                            <span style={{
                              fontSize: 11, fontWeight: 600, color: "#fff",
                              background: doc.doc_complexity === "HIGH" ? "#f59e0b" : "#22c55e",
                              padding: "2px 7px", borderRadius: 10,
                            }}>{doc.doc_complexity}</span>
                          ) : "-"}
                        </td>
                        <td data-testid="neo4j-sync-cell" style={{ padding: "10px 12px", fontWeight: 700 }}>
                          <span style={{ color: doc.neo4j_synced === true ? "#22c55e" : "#cbd5e1" }}>
                            {doc.neo4j_synced == null ? "—" : doc.neo4j_synced ? "✓" : "-"}
                          </span>
                        </td>
                        <td style={{ padding: "10px 12px" }}>
                          <span style={{
                            fontSize: 11, fontWeight: 600, color: "#fff",
                            background: STATUS_COLOR[doc.status] ?? "#94a3b8",
                            padding: "2px 8px", borderRadius: 10, whiteSpace: "nowrap",
                          }}>{STATUS_LABEL[doc.status] ?? doc.status}</span>
                        </td>
                        <td style={{ padding: "10px 12px", color: "#94a3b8", fontSize: 12, whiteSpace: "nowrap" }}>
                          {doc.created_at ? new Date(doc.created_at).toLocaleDateString("ko-KR") : "-"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Pagination */}
          {total > STORED_PAGE && (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 16px", borderTop: "1px solid #f1f5f9", fontSize: 13, color: "#64748b" }}>
              <span>{total} total</span>
              <div style={{ display: "flex", gap: 6 }}>
                <button onClick={() => void load(offset - STORED_PAGE)} disabled={!hasPrev || loading} style={btnSt.page}>Previous</button>
                <button onClick={() => void load(offset + STORED_PAGE)} disabled={!hasNext || loading} style={btnSt.page}>Next</button>
              </div>
            </div>
          )}
        </div>

        {/* Right detail panel */}
        {selected && (
          <div style={{
            width: 380, flexShrink: 0, background: "#fff", borderRadius: 12,
            border: "1px solid #e2e8f0", overflow: "hidden",
            boxShadow: "0 2px 8px rgba(0,0,0,0.06)",
          }}>
            {/* Panel header */}
            <div style={{ padding: "12px 16px", borderBottom: "1px solid #f1f5f9", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <span style={{ fontSize: 13, fontWeight: 700, color: "#1e293b" }}>
                {selected.title ?? selected.doc_id.slice(0, 18) + "…"}
              </span>
              <button
                onClick={() => setSelected(null)}
                style={{ background: "none", border: "none", fontSize: 16, cursor: "pointer", color: "#94a3b8", lineHeight: 1 }}
              >✕</button>
            </div>

            {/* Panel tabs */}
            <div style={{ display: "flex", borderBottom: "1px solid #f1f5f9" }}>
              {DETAIL_TABS.map(({ key, label }) => (
                <button
                  key={key}
                  onClick={() => setDetailTab(key)}
                  style={{
                    flex: 1, padding: "8px 4px", fontSize: 12,
                    fontWeight: detailTab === key ? 700 : 500,
                    color: detailTab === key ? "#6366f1" : "#64748b",
                    background: "none", border: "none",
                    borderBottom: detailTab === key ? "2px solid #6366f1" : "2px solid transparent",
                    cursor: "pointer",
                  }}
                >{label}</button>
              ))}
            </div>

            {/* Panel content */}
            <div style={{ padding: 16, maxHeight: 520, overflowY: "auto" }}>
              {detailTab === "status" ? (
                <DocStatusPanel
                  doc={selected}
                  details={details}
                  detailLoading={detailLoading}
                  onRefresh={() => { void load(offset); setSelected(null); }}
                />
              ) : (
                <DocUsagePanel docId={selected.doc_id} />
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ── PipelineStatusPanel (processing status) ───────────────────────────────────────────
const PIPELINE_STATUSES = ["processing", "failed", "hitl_pending"] as const;

function PipelineStatusPanel() {
  const [docs, setDocs]         = useState<DocListItem[]>([]);
  const [loading, setLoading]   = useState(true);
  const [selected, setSelected] = useState<DocListItem | null>(null);
  const [details, setDetails]   = useState<DocDetailsResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  useEffect(() => {
    void (async () => {
      setLoading(true);
      try {
        const results = await Promise.allSettled(
          PIPELINE_STATUSES.map(s => listDocuments(s, 100, 0)),
        );
        const allDocs = results
          .flatMap(r => r.status === "fulfilled" ? r.value.docs : [])
          .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
        setDocs(allDocs);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleSelect = useCallback(async (doc: DocListItem) => {
    setSelected(doc);
    if (details?.doc_id === doc.doc_id) return;
    setDetails(null);
    setDetailLoading(true);
    try {
      setDetails(await getDocDetails(doc.doc_id));
    } catch {
      setDetails(null);
    } finally {
      setDetailLoading(false);
    }
  }, [details]);

  return (
    <div style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
      <div style={{ width: 280, flexShrink: 0, background: "#fff", borderRadius: 12, border: "1px solid #e2e8f0", overflow: "hidden" }}>
        <div style={{ padding: "12px 16px", borderBottom: "1px solid #f1f5f9", fontSize: 14, fontWeight: 700 }}>
          Processing / Failed {!loading && `(${docs.length})`}
        </div>
        {loading ? (
          <div style={{ padding: 24, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>Loading...</div>
        ) : docs.length === 0 ? (
          <div style={{ padding: 24, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>No documents are being processed.</div>
        ) : docs.map(doc => (
          <div
            key={doc.doc_id}
            onClick={() => void handleSelect(doc)}
            style={{
              padding: "10px 16px", borderBottom: "1px solid #f8fafc", cursor: "pointer",
              background: selected?.doc_id === doc.doc_id ? "#eff6ff" : "transparent",
            }}
          >
            <div style={{ fontSize: 13, fontWeight: 500, color: "#1e293b", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {doc.title ?? doc.doc_id.slice(0, 18) + "…"}
            </div>
            <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 2 }}>{doc.status}</div>
          </div>
        ))}
      </div>

      <div style={{ flex: 1, minWidth: 0 }}>
        {selected ? (
          detailLoading ? (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8" }}>Loading...</div>
          ) : details ? (
            <PipelineFlow traces={details.agent_traces} isProcessing={selected.status === "processing"} />
          ) : (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8" }}>Failed to load</div>
          )
        ) : (
          <div style={{ padding: 48, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>
            Select a document on the left to see its pipeline status.
          </div>
        )}
      </div>
    </div>
  );
}

// ── ParsePreviewPanel (parsing preview) ─────────────────────────────────────────
function ParsePreviewPanel() {
  const [docs, setDocs]         = useState<DocListItem[]>([]);
  const [loading, setLoading]   = useState(true);
  const [selected, setSelected] = useState<DocListItem | null>(null);
  const [details, setDetails]   = useState<DocDetailsResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  useEffect(() => {
    void (async () => {
      setLoading(true);
      try {
        const [storedRes, partialRes] = await Promise.all([
          listDocuments("stored", 100, 0),
          listDocuments("stored_partial", 100, 0),
        ]);
        const allDocs = [...storedRes.docs, ...partialRes.docs]
          .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
        setDocs(allDocs);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleSelect = useCallback(async (doc: DocListItem) => {
    setSelected(doc);
    if (details?.doc_id === doc.doc_id) return;
    setDetails(null);
    setDetailLoading(true);
    try {
      setDetails(await getDocDetails(doc.doc_id));
    } catch {
      setDetails(null);
    } finally {
      setDetailLoading(false);
    }
  }, [details]);

  return (
    <div style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
      <div style={{ width: 260, flexShrink: 0, background: "#fff", borderRadius: 12, border: "1px solid #e2e8f0", overflow: "hidden" }}>
        <div style={{ padding: "12px 16px", borderBottom: "1px solid #f1f5f9", fontSize: 14, fontWeight: 700 }}>
          Select a document {!loading && `(${docs.length})`}
        </div>
        {loading ? (
          <div style={{ padding: 24, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>Loading...</div>
        ) : docs.length === 0 ? (
          <div style={{ padding: 24, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>No stored documents.</div>
        ) : (
          <div style={{ maxHeight: "70vh", overflowY: "auto" }}>
            {docs.map(doc => (
              <div
                key={doc.doc_id}
                onClick={() => void handleSelect(doc)}
                style={{
                  padding: "10px 16px", borderBottom: "1px solid #f8fafc", cursor: "pointer",
                  background: selected?.doc_id === doc.doc_id ? "#eff6ff" : "transparent",
                }}
              >
                <div style={{ fontSize: 13, fontWeight: 500, color: "#1e293b", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {doc.title ?? doc.doc_id.slice(0, 18) + "…"}
                </div>
                <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 2 }}>
                  {doc.file_type?.toUpperCase()} · {doc.created_at ? new Date(doc.created_at).toLocaleDateString("ko-KR") : "-"}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div style={{ flex: 1, minWidth: 0 }}>
        {selected ? (
          detailLoading ? (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8" }}>Loading chunks...</div>
          ) : details && details.chunks.length > 0 ? (
            <DocumentAnalyzer chunks={details.chunks} docId={selected.doc_id} />
          ) : details ? (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>No chunk data.</div>
          ) : (
            <div style={{ padding: 48, textAlign: "center", color: "#94a3b8" }}>Failed to load</div>
          )
        ) : (
          <div style={{ padding: 48, textAlign: "center", color: "#94a3b8", fontSize: 13 }}>
            Select a document on the left to see its chunk analysis.
          </div>
        )}
      </div>
    </div>
  );
}

// ── Button styles ──────────────────────────────────────────────────────────────
const btnSt = {
  refresh: {
    padding: "4px 10px", fontSize: 14, borderRadius: 6,
    border: "1px solid #e2e8f0", background: "#f8fafc",
    color: "#475569", cursor: "pointer",
  } as React.CSSProperties,
  page: {
    padding: "5px 12px", fontSize: 12, borderRadius: 6,
    border: "1px solid #e2e8f0", background: "#fff",
    color: "#475569", cursor: "pointer",
  } as React.CSSProperties,
};

// ── Main Page ──────────────────────────────────────────────────────────────────
export default function KmsManagePage() {
  const [tab, setTab] = useState<Tab>("upload");
  const [highlightDocId, setHighlightDocId] = useState<string | null>(null);

  return (
    <div style={{ background: "#f8fafc", minHeight: "100%" }}>
      {/* Tab bar */}
      <div style={{
        display: "flex", gap: 0,
        borderBottom: "2px solid #e2e8f0",
        background: "#fff",
        padding: "0 24px",
        position: "sticky", top: 0, zIndex: 10,
        overflowX: "auto",
      }}>
        <TabBtn active={tab === "upload"}   onClick={() => setTab("upload")}>📄 Upload</TabBtn>
        <TabBtn active={tab === "pipeline"} onClick={() => setTab("pipeline")}>⚙️ Processing Status</TabBtn>
        <TabBtn active={tab === "analyzer"} onClick={() => setTab("analyzer")}>🔬 Parsing Preview</TabBtn>
        <TabBtn active={tab === "hitl"}     onClick={() => setTab("hitl")}>🔍 HITL Review</TabBtn>
        <TabBtn active={tab === "stored"}   onClick={() => setTab("stored")}>✅ Stored Documents</TabBtn>
      </div>

      {/* Content */}
      <div style={{ padding: "20px 24px" }}>
        {tab === "upload"   && <DocumentUpload isVisible={tab === "upload"} onGoToStored={(docId) => { setHighlightDocId(docId); setTab("stored"); }} />}
        {tab === "pipeline" && <PipelineStatusPanel />}
        {tab === "analyzer" && <ParsePreviewPanel />}
        {tab === "hitl"     && <HitlQueue />}
        {tab === "stored"   && <StoredDocsList highlightDocId={highlightDocId} />}
      </div>
    </div>
  );
}
