# TODOS

## KMS Document Management Panel — Technical Info Tab Removed (Done)

~~Role-based visibility for the `[Technical Info]` tab~~ → **judged unnecessary, so the tab itself was removed (2026-06-12)**

Regular users do not need the chunk analysis (`DocumentAnalyzer`) + pipeline (`PipelineFlow`).
Current tabs: **Document Status | Usage & Related** (2 tabs)

---

## StoredDocsList Pagination Bug

**What:** `StoredDocsList` fetches the `stored` and `stored_partial` lists separately with the same `offset/limit`, then merges and re-sorts them on the client. As a result, clicking "page 2" merges page 2 of each status instead of showing page 2 of the combined list.

**Why it is OK for now:** There are few documents and users rarely change pages, so nobody notices the bug. It could show up when users actively manage documents through the document status tab.

**Fix:** Combine the two statuses into one backend query (`upload_status IN ('stored', 'stored_partial')`), or fetch the whole list at once in the frontend and switch to client-side pagination.

**Context:** Identified in the `/plan-eng-review` external review (2026-06-12).
