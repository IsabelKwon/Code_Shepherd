interface GraphDiffSummaryCardProps {
  newCount: number;
  updateCount: number;
  mergeCount: number;
}

export function GraphDiffSummaryCard({ newCount, updateCount, mergeCount }: GraphDiffSummaryCardProps) {
  return (
    <div className="flex gap-4 rounded-lg border bg-white px-4 py-3 text-sm shadow-sm">
      <span>New <strong className="text-sky-700">{newCount}</strong></span>
      <span className="text-gray-300">·</span>
      <span>Updated <strong className="text-violet-700">{updateCount}</strong></span>
      <span className="text-gray-300">·</span>
      <span>Merged <strong className="text-amber-700">{mergeCount}</strong></span>
    </div>
  );
}
