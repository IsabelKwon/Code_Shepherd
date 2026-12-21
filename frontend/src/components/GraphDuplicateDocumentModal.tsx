import { GraphButton } from "./GraphBadge";

interface GraphDuplicateDocumentModalProps {
  url: string;
  onClose: () => void;
}

export function GraphDuplicateDocumentModal({ url, onClose }: GraphDuplicateDocumentModalProps) {
  return (
    <div role="dialog" aria-label="Duplicate document"
         className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative w-[440px] max-w-[90vw] bg-white rounded-2xl shadow-2xl p-6 flex flex-col gap-4">
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center
                           rounded-full bg-amber-100 text-amber-600 text-lg">
            ⚠
          </span>
          <div>
            <h3 className="font-serif text-lg font-bold text-stone-900">Duplicate document</h3>
            <p className="text-sm text-stone-600 mt-1 break-all">
              <span className="font-mono text-stone-800">{url}</span>
              has already been added to the knowledge graph.
            </p>
          </div>
        </div>
        <div className="flex justify-end">
          <GraphButton variant="primary" onClick={onClose}>OK</GraphButton>
        </div>
      </div>
    </div>
  );
}
