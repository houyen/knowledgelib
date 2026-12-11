import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import chunk_index  # noqa: E402
from agent_client import KnowledgeLibClient  # noqa: E402


def _unit(uid, question):
    return {"id": uid, "canonical_question": question, "aliases": [], "domain": "software > x",
            "entity_type": "reference", "content_preview": "intro"}


def _repo(tmp_path):
    units = [_unit("a/deep", "Release runbook"), _unit("a/other", "Bake bread")]
    filler = "## Setup\n" + "plain words here. " * 200
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "deep.md").write_text(
        f"---\nid: a/deep\n---\n{filler}\n\n## Rollback\nRun the zanzibar script first.\n", encoding="utf-8")
    (tmp_path / "a" / "other.md").write_text("# Bread\nflour and water\n", encoding="utf-8")
    (tmp_path / "catalog.json").write_text(json.dumps({"units": units}), encoding="utf-8")
    return units


def test_chunk_splits_on_headings_and_caps_size():
    chunks = chunk_index.chunk("# A\n" + "x " * 2000 + "\n## B\ntail")
    assert all(len(c) <= chunk_index.MAX_CHARS for c in chunks)
    assert chunks[-1].endswith("tail")


def test_heading_inside_code_fence_is_not_a_split():
    body = "## A\n" + "a " * 200 + "\n```sh\n# comment\n" + "b " * 200 + "\n```\n"
    assert len(chunk_index.chunk(body)) == 1


def test_detail_deep_in_body_is_found_only_with_chunk_index(tmp_path):
    units = _repo(tmp_path)
    assert KnowledgeLibClient(str(tmp_path)).search("zanzibar script") == []
    chunk_index.build(str(tmp_path), units)
    hits = KnowledgeLibClient(str(tmp_path)).search("zanzibar script")
    assert [h["id"] for h in hits] == ["a/deep"]
    assert hits[0]["canonical_question"] == "Release runbook"


def test_unit_dropped_from_catalog_is_ignored_by_stale_index(tmp_path):
    units = _repo(tmp_path)
    chunk_index.build(str(tmp_path), units)
    (tmp_path / "catalog.json").write_text(json.dumps({"units": units[1:]}), encoding="utf-8")
    assert KnowledgeLibClient(str(tmp_path)).search("zanzibar script") == []


def test_corrupt_index_falls_back_to_head_keyword_search(tmp_path):
    _repo(tmp_path)
    path = chunk_index.index_path(str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("not a database")
    assert KnowledgeLibClient(str(tmp_path)).search("bake bread")[0]["id"] == "a/other"
