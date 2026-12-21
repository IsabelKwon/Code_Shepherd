import type { GraphEdge, GraphNode } from "@/types/graphPipeline";
import { SEVERITY_CLASS } from "@/lib/graphFormatters";
import { DomainBadge, ActionBadge, GraphButton, NewTagBadge } from "./GraphBadge";

interface GraphConceptInspectorProps {
  node: GraphNode | null;
  allNodes?: GraphNode[];
  edges?: GraphEdge[];
  isDraft: boolean;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
  onClose: () => void;
}

export function GraphConceptInspector({
  node,
  allNodes = [],
  edges = [],
  isDraft,
  onApprove,
  onReject,
  onClose,
}: GraphConceptInspectorProps) {
  if (!node) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border bg-white
                      text-sm text-gray-400">
        Click a node
      </div>
    );
  }

  const nodesById = new Map(allNodes.map((n) => [n.id, n]));
  const mechanismNodes = edges
    .filter((e) => e.source === node.id && e.type === "MITIGATED_BY")
    .map((e) => nodesById.get(e.target))
    .filter((n): n is GraphNode => Boolean(n));
  const codeExamplesFor = (mechanismId: string) =>
    edges
      .filter((e) => e.source === mechanismId && e.type === "HAS_EXAMPLE")
      .map((e) => nodesById.get(e.target))
      .filter((n): n is GraphNode => Boolean(n));

  return (
    <div className="flex flex-col gap-3 rounded-lg border bg-white p-4 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-gray-900">{node.name}</span>
          {node.is_new && <NewTagBadge />}
          {node.domains?.map((d) => (
            <DomainBadge key={d} domain={d} size="sm" />
          ))}
          {node.infer_action && (
            <ActionBadge
              action={node.infer_action}
              confidence={node.infer_confidence}
              target={node.target_concept_name}
            />
          )}
        </div>
        <button
          onClick={onClose}
          className="shrink-0 text-gray-400 hover:text-gray-600 text-sm"
          aria-label="Close"
        >
          ✕
        </button>
      </div>

      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
        {node.cwe_id && (
          <>
            <dt className="text-gray-400 whitespace-nowrap">CWE</dt>
            <dd className="font-mono text-gray-800">{node.cwe_id}</dd>
          </>
        )}
        {node.owasp_id && (
          <>
            <dt className="text-gray-400 whitespace-nowrap">OWASP</dt>
            <dd className="font-mono text-gray-800">{node.owasp_id}</dd>
          </>
        )}
        {node.severity && (
          <>
            <dt className="text-gray-400">Severity</dt>
            <dd className={SEVERITY_CLASS[node.severity] ?? ""}>{node.severity}</dd>
          </>
        )}
        {node.description_ko && (
          <>
            <dt className="text-gray-400 pt-0.5">Description</dt>
            <dd className="text-gray-800 leading-relaxed">{node.description_ko}</dd>
          </>
        )}
        {node.aliases && node.aliases.length > 0 && (
          <>
            <dt className="text-gray-400 pt-0.5">Aliases</dt>
            <dd className="flex flex-wrap gap-1">
              {node.aliases.map((a) => (
                <span key={a} className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-700">
                  {a}
                </span>
              ))}
            </dd>
          </>
        )}
        {node.infer_confidence != null && (
          <>
            <dt className="text-gray-400">Confidence</dt>
            <dd className="flex items-center gap-2">
              <div className="h-1.5 w-24 rounded-full bg-gray-200">
                <div
                  className="h-full rounded-full bg-blue-500 transition-all"
                  style={{ width: `${node.infer_confidence * 100}%` }}
                />
              </div>
              <span className="text-xs text-gray-500">
                {(node.infer_confidence * 100).toFixed(1)}%
              </span>
            </dd>
          </>
        )}
      </dl>

      {node.node_type !== "Concept" && node.mechanisms?.length === 0 && (
        <p className="text-xs text-gray-400 italic">No code examples</p>
      )}

      {node.node_type !== "Concept" && node.mechanisms && node.mechanisms.length > 0 && (
        <div className="flex flex-col gap-2 border-t pt-3 text-sm">
          <span className="text-xs font-semibold uppercase tracking-wide text-gray-400">
            Code examples
          </span>
          {node.mechanisms.map((mech) => (
            <div key={mech.mechanism_name} className="flex flex-col gap-1.5">
              <p className="font-medium text-gray-800">{mech.mechanism_name}</p>
              {mech.code_examples.map((ce, idx) => (
                <div key={`${mech.mechanism_name}-${idx}`} className="rounded-md bg-gray-50 p-2">
                  <div className="mb-1 flex flex-wrap gap-1">
                    <span className="rounded bg-violet-100 px-1.5 py-0.5 text-xs text-violet-800">
                      {ce.lang}
                      {ce.framework ? `/${ce.framework}` : ""}
                    </span>
                  </div>
                  <pre className="overflow-x-auto rounded bg-gray-900 p-2 text-xs text-gray-100">
                    <code>{ce.code}</code>
                  </pre>
                  {ce.description && (
                    <p className="mt-1 text-xs text-gray-500">{ce.description}</p>
                  )}
                </div>
              ))}
            </div>
          ))}
        </div>
      )}

      {node.node_type === "Concept" && (
        <div className="flex flex-col gap-2 border-t pt-3 text-sm">
          {node.root_cause && (
            <div>
              <dt className="inline text-gray-400">Root cause</dt>{" "}
              <dd className="inline font-mono text-gray-800">{node.root_cause}</dd>
            </div>
          )}
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-semibold uppercase tracking-wide text-gray-400">
              Mitigations
            </span>
            {mechanismNodes.length > 0 ? (
              mechanismNodes.map((m) => (
                <div key={m.id} className="rounded-md bg-gray-50 p-2">
                  <p className="font-medium text-gray-800">{m.name}</p>
                  <div className="mt-1 flex flex-col gap-1.5">
                    {codeExamplesFor(m.id).map((ce) => (
                      <div key={ce.id} className="flex flex-col gap-1">
                        <span className="self-start rounded bg-violet-100 px-1.5 py-0.5 text-xs text-violet-800">
                          {ce.lang}
                          {ce.framework ? `/${ce.framework}` : ""}
                        </span>
                        {ce.code && (
                          <pre className="overflow-x-auto rounded bg-gray-900 p-2 text-xs text-gray-100">
                            <code>{ce.code}</code>
                          </pre>
                        )}
                        {ce.description && (
                          <p className="text-xs text-gray-500">{ce.description}</p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              ))
            ) : node.mechanisms && node.mechanisms.length > 0 ? (
              node.mechanisms.map((mech) => (
                <div key={mech.mechanism_name} className="rounded-md bg-gray-50 p-2">
                  <p className="font-medium text-gray-800">{mech.mechanism_name}</p>
                  <div className="mt-1 flex flex-col gap-1.5">
                    {mech.code_examples.map((ce, idx) => (
                      <div key={`${mech.mechanism_name}-${idx}`} className="flex flex-col gap-1">
                        <span className="self-start rounded bg-violet-100 px-1.5 py-0.5 text-xs text-violet-800">
                          {ce.lang}
                          {ce.framework ? `/${ce.framework}` : ""}
                        </span>
                        {ce.code && (
                          <pre className="overflow-x-auto rounded bg-gray-900 p-2 text-xs text-gray-100">
                            <code>{ce.code}</code>
                          </pre>
                        )}
                        {ce.description && (
                          <p className="text-xs text-gray-500">{ce.description}</p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              ))
            ) : (
              <p className="text-xs italic text-gray-400">No mechanisms registered</p>
            )}
          </div>
        </div>
      )}

      {isDraft && (
        <div className="flex gap-2 border-t pt-3">
          <GraphButton variant="primary" onClick={() => onApprove(node.id)}>Approve</GraphButton>
          <GraphButton variant="danger" onClick={() => onReject(node.id)}>Reject</GraphButton>
        </div>
      )}
    </div>
  );
}
