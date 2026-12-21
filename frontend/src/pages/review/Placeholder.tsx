export default function ReviewPlaceholder() {
  return (
    <div className="flex flex-col items-center justify-center h-full py-24" data-testid="placeholder-review">
      <p className="text-4xl mb-4">🔍</p>
      <h2 className="text-lg font-semibold text-notion-text mb-2">PR Review</h2>
      <p className="text-sm text-notion-text-secondary">Coming soon — available once the m2/m3/m4 modules are implemented.</p>
    </div>
  );
}
