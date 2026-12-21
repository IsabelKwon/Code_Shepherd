"""
TDD: improve entity_name_recall — add Organization/Role/Metric types to the Stage 5 prompt
Current avg_entity_name_recall = 0.536 → target 0.60

Problem:
  _SYSTEM_PROMPT names only 3 types, "Technology / Pattern / Concept"
  → Organization, Role, Metric and Endpoint (API) entities are missed completely

This file checks that the content of _SYSTEM_PROMPT is complete.
The actual LLM extraction improvement is confirmed with run_eval.py after re-running the pipeline.
"""

import pytest
from app.pipeline.stage5_metadata_agent import _SYSTEM_PROMPT, _METADATA_PROMPT


class TestStage5SystemPromptEntityGuidance:
    """_SYSTEM_PROMPT must state that Concept = role + organization + metric concepts."""

    def test_prompt_mentions_organization(self):
        """Must instruct extraction of organization/group entities."""
        assert "조직" in _SYSTEM_PROMPT or "organization" in _SYSTEM_PROMPT.lower()  # RED

    def test_prompt_mentions_role(self):
        """Must instruct extraction of role entities."""
        assert "역할" in _SYSTEM_PROMPT or "role" in _SYSTEM_PROMPT.lower()  # RED

    def test_prompt_mentions_metric(self):
        """Must instruct extraction of metric/figure entities."""
        assert "지표" in _SYSTEM_PROMPT or "metric" in _SYSTEM_PROMPT.lower()  # RED

    def test_concept_type_explanation_includes_nontechnical(self):
        """The Concept type description must include roles/organizations in addition to technical concepts."""
        # '역할' (role) or '조직' (organization) must appear near the "Concept" description line
        lines = _SYSTEM_PROMPT.splitlines()
        concept_lines = [l for l in lines if "Concept" in l or "concept" in l.lower()]
        combined = " ".join(concept_lines)
        assert "역할" in combined or "조직" in combined or "role" in combined.lower()  # RED

    def test_technology_type_includes_endpoints(self):
        """The Technology type description must include API endpoints."""
        assert "엔드포인트" in _SYSTEM_PROMPT or "endpoint" in _SYSTEM_PROMPT.lower()  # RED


class TestStage5MetadataPromptTagGuidance:
    """_METADATA_PROMPT must state the language/scope criteria for generating tags."""

    def test_metadata_prompt_specifies_tag_count(self):
        """The tag count criterion (7–10) must be stated."""
        assert "7" in _METADATA_PROMPT or "8" in _METADATA_PROMPT  # RED

    def test_metadata_prompt_specifies_korean_preference(self):
        """Must instruct that Korean documents prefer Korean tags."""
        assert "한국어" in _METADATA_PROMPT or "언어" in _METADATA_PROMPT  # RED

    def test_metadata_prompt_entity_example_includes_org(self):
        """The entity examples must include the organization type."""
        # The JSON example must contain a description related to organization
        assert "조직" in _METADATA_PROMPT or "Organization" in _METADATA_PROMPT  # RED
