import { describe, it, expect } from "vitest";
import { graphPipelineApi } from "@/lib/graphPipelineApi";

describe("graphPipelineApi", () => {
  it("checkDuplicate — returns is_duplicate=false for a URL that is not a duplicate", async () => {
    // Arrange
    const url = "https://docs.example.com/guide";
    // Act
    const res = await graphPipelineApi.checkDuplicate(url);
    // Assert
    expect(res.data.is_duplicate).toBe(false);
  });

  it("triggerPipeline — 202 response with session_id", async () => {
    // Arrange
    const docId = "doc-123";
    // Act
    const res = await graphPipelineApi.triggerPipeline(docId);
    // Assert
    expect(res.data.session_id).toBe("sess-123");
    expect(res.status).toBe(202);
  });

  it("getStaging — returns an items array", async () => {
    // Arrange
    const sessionId = "sess-123";
    // Act
    const res = await graphPipelineApi.getStaging(sessionId);
    // Assert
    expect(Array.isArray(res.data.items)).toBe(true);
  });

  it("getTopology — returns nodes and edges arrays", async () => {
    // Arrange
    // Act
    const res = await graphPipelineApi.getTopology();
    // Assert
    expect(Array.isArray(res.data.nodes)).toBe(true);
    expect(Array.isArray(res.data.edges)).toBe(true);
  });

  it("approveAll — approves the whole session", async () => {
    // Arrange
    const sessionId = "sess-123";
    // Act
    const res = await graphPipelineApi.approveAll(sessionId);
    // Assert
    expect(res.status).toBe(200);
  });
});
