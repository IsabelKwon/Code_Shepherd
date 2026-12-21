"""Loader extension — document front matter (numbers) → convention_policies UPSERT,
   only the prose body is embedded (front matter is kept out of the vectors). External dependencies are isolated with monkeypatch.
"""
import textwrap
from pathlib import Path

import pytest

from rag import load_conventions

CONV_DIR = Path(__file__).resolve().parents[1] / "conventions"


# ─── 1) _split_frontmatter: separates meta (dict) + body ──────────────────────
def test_split_frontmatter_parses_meta_and_body():
    content = textwrap.dedent("""\
        ---
        policy_key: coverage
        rule_id: TEST-001
        params:
          default: 0.80
          payment: 0.90
        ---
        # 테스트 커버리지 가이드
        본문 산문입니다.
    """)
    meta, body = load_conventions._split_frontmatter(content)
    assert meta["policy_key"] == "coverage"
    assert meta["params"]["payment"] == 0.90
    assert body.startswith("# 테스트 커버리지 가이드")
    assert "---" not in body
    assert "policy_key" not in body          # The front matter is removed from the body


# ─── 2) document without front matter → (None, original text) ────────────────
def test_split_frontmatter_none_when_absent():
    content = "# 그냥 문서\n본문만 있음.\n"
    meta, body = load_conventions._split_frontmatter(content)
    assert meta is None
    assert body == content


# ─── 3) load_from_dir: policy UPSERT + embeds only the body ───────────────────
def test_load_from_dir_upserts_policy_and_embeds_body(tmp_path, monkeypatch):
    # 2 documents: one with front matter (coverage), one without (prose only)
    (tmp_path / "01_cov.md").write_text(textwrap.dedent("""\
        ---
        policy_key: coverage
        rule_id: TEST-001
        params:
          default: 0.80
          payment: 0.90
        ---
        # 커버리지 가이드
        테스트는 변경의 일부입니다.
    """), encoding="utf-8")
    (tmp_path / "02_edge.md").write_text(
        "# 엣지케이스 가이드\nnull을 항상 처리하세요.\n", encoding="utf-8")

    from config import policy_store
    upserts = []
    monkeypatch.setattr(policy_store, "ensure_table", lambda conn: None)
    monkeypatch.setattr(policy_store, "upsert_policy",
                        lambda conn, k, r, p: upserts.append((k, r, p)))

    captured = {}

    def fake_embed_and_store(records, conn, embed=None):
        captured["records"] = records
        return len(records)
    monkeypatch.setattr(load_conventions, "embed_and_store", fake_embed_and_store)

    n = load_conventions.load_from_dir(str(tmp_path), conn=object())

    # Only 1 policy is UPSERTed (coverage), with exact values
    assert len(upserts) == 1
    key, rule_id, params = upserts[0]
    assert key == "coverage"
    assert rule_id == "TEST-001"
    assert params == {"default": 0.80, "payment": 0.90}

    # 2 embedding records, no front matter (---, policy_key) in the body
    assert n == 2
    contents = [r["content"] for r in captured["records"]]
    assert all("policy_key" not in c and "params:" not in c for c in contents)
    assert any("커버리지 가이드" in c for c in contents)


# ─── 4) collects policies from the real conventions/ docs (coverage+complexity) ─
def test_real_docs_collect_coverage_and_complexity(monkeypatch):
    from config import policy_store
    upserts = {}
    monkeypatch.setattr(policy_store, "ensure_table", lambda conn: None)
    monkeypatch.setattr(policy_store, "upsert_policy",
                        lambda conn, k, r, p: upserts.__setitem__(k, (r, p)))
    monkeypatch.setattr(load_conventions, "embed_and_store",
                        lambda records, conn, embed=None: len(records))

    load_conventions.load_from_dir(str(CONV_DIR), conn=object())

    # Was the complexity policy collected from the real document?
    assert "complexity" in upserts
    rule_id, params = upserts["complexity"]
    assert rule_id == "PERF-001"
    assert params == {"minor_depth": 2, "major_depth": 3}
    # The coverage policy is unchanged too (no regression)
    assert "coverage" in upserts
    assert upserts["coverage"][1]["default"] == 0.80
