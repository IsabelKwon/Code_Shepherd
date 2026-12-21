import { useState, useCallback } from "react";
import type { GraphNode, GraphEdge, StagingConcept } from "@/types/graphPipeline";

interface UseGraphMergeResult {
  draftNodes: GraphNode[];
  draftEdges: GraphEdge[];
  applyDraftNodes: (items: StagingConcept[], baseNodes: GraphNode[]) => void;
  clearDraft: () => void;
}

export function useGraphMerge(): UseGraphMergeResult {
  const [draftNodes, setDraftNodes] = useState<GraphNode[]>([]);
  const [draftEdges, setDraftEdges] = useState<GraphEdge[]>([]);

  const applyDraftNodes = useCallback(
    (items: StagingConcept[], baseNodes: GraphNode[]) => {
      const existingIds = new Set(baseNodes.map((n) => n.id));
      const newNodes: GraphNode[] = [];
      const newEdges: GraphEdge[] = [];

      for (const item of items) {
        if (item.state === "REJECTED") continue;
        const isApproved = item.state === "APPROVED";

        switch (item.infer_action) {
          case "MERGE": {
            // Before approval: show the target node with a MERGE_PENDING ring + the merge candidate as a DRAFT dashed line; after approval: back to normal (no node added)
            if (isApproved) break;
            const target = baseNodes.find(
              (n) => n.name === item.target_concept_name
            );
            if (target) {
              newNodes.push({ ...target, status: "MERGE_PENDING" });
              newEdges.push({ source: item.id, target: target.id, type: "RELATED_TO" });
            }
            newNodes.push({ ...item, status: "DRAFT", is_staging: true, is_new: true });
            break;
          }
          case "RELATED_TO": {
            // Before approval: DRAFT dashed line + orange NEW ring; after approval: switches to solid COMMITTED in real time
            const draftNode: GraphNode = isApproved
              ? { ...item, status: "COMMITTED", is_staging: false, is_new: false }
              : { ...item, status: "DRAFT", is_staging: true, is_new: true };
            newNodes.push(draftNode);
            if (item.target_concept_name) {
              const targetNode = baseNodes.find(
                (n) => n.name === item.target_concept_name
              );
              if (targetNode) {
                newEdges.push({
                  source: item.id,
                  target: targetNode.id,
                  type: "RELATED_TO",
                });
              }
            }
            break;
          }
          case "NEW":
          default:
            if (!existingIds.has(item.id)) {
              newNodes.push(
                isApproved
                  ? { ...item, status: "COMMITTED", is_staging: false, is_new: false }
                  : { ...item, status: "DRAFT", is_staging: true, is_new: true }
              );
            }
            break;
        }
      }

      setDraftNodes(newNodes);
      setDraftEdges(newEdges);
    },
    []
  );

  const clearDraft = useCallback(() => {
    setDraftNodes([]);
    setDraftEdges([]);
  }, []);

  return { draftNodes, draftEdges, applyDraftNodes, clearDraft };
}
