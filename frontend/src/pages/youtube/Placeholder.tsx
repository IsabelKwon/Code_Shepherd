export default function YoutubePlaceholder() {
  return (
    <div
      className="flex flex-col items-center justify-center h-full py-24"
      data-testid="placeholder-youtube"
    >
      <p className="text-4xl mb-4">▶️</p>
      <h2 className="text-lg font-semibold text-notion-text mb-2">YouTube Picks</h2>
      <p className="text-sm text-notion-text-secondary">
        Coming soon — available once the m5 module is implemented.
      </p>
    </div>
  );
}
