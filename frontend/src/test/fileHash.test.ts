/**
 * FE-1 — computeFileHash pure unit tests
 * uses the real Web Crypto API without vi.mock
 */

import { describe, it, expect } from "vitest";
import { computeFileHash } from "../lib/fileHash";

describe("computeFileHash (Web Crypto SHA256)", () => {
  it("returns the same hash for the same file content", async () => {
    const content = new Uint8Array([1, 2, 3, 4, 5]);
    const file1 = new File([content], "a.pdf", { type: "application/pdf" });
    const file2 = new File([content], "b.pdf", { type: "application/pdf" });

    const hash1 = await computeFileHash(file1);
    const hash2 = await computeFileHash(file2);

    expect(hash1).toBe(hash2);
    expect(hash1).toHaveLength(64);
  });

  it("returns a different hash for different content", async () => {
    const file1 = new File([new Uint8Array([1, 2, 3])], "a.pdf");
    const file2 = new File([new Uint8Array([4, 5, 6])], "b.pdf");

    const hash1 = await computeFileHash(file1);
    const hash2 = await computeFileHash(file2);

    expect(hash1).not.toBe(hash2);
  });

  it("the hash is a 64-character lowercase hex string", async () => {
    const file = new File(["hello world"], "test.txt");
    const hash = await computeFileHash(file);

    expect(/^[0-9a-f]{64}$/.test(hash)).toBe(true);
  });

  it("'hello world' matches the known SHA256 value", async () => {
    const file = new File(["hello world"], "test.txt");
    const hash = await computeFileHash(file);
    // SHA256("hello world") = b94d27b9934d3e08a52e52d7da7dabfac484efe04294e576
    expect(hash).toBe("b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9");
  });
});
