/**
 * Computes the SHA256 hex digest of a File with the browser Web Crypto API.
 * Used for the /kms/check-duplicate call before upload.
 */
export async function computeFileHash(file: File): Promise<string> {
  const raw = await file.arrayBuffer();
  // Pass Uint8Array (TypedArray) instead of ArrayBuffer —
  // jsdom 24's SubtleCrypto.digest rejects ArrayBuffer but accepts TypedArray
  const hashBuffer = await crypto.subtle.digest("SHA-256", new Uint8Array(raw));
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map((b) => b.toString(16).padStart(2, "0")).join("");
}
