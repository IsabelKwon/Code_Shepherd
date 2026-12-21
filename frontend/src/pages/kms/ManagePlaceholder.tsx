export default function KmsManagePlaceholder() {
  return (
    <div
      className="flex flex-col items-center justify-center h-full py-24"
      data-testid="placeholder-kms-manage"
    >
      <p className="text-4xl mb-4">📄</p>
      <h2 className="text-lg font-semibold text-notion-text mb-2">KMS Documents</h2>
      <p className="text-sm text-notion-text-secondary">
        Coming soon — adding and removing documents will be available once the m0 pipeline is connected.
      </p>
    </div>
  );
}
