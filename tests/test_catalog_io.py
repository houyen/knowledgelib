import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

import alias_overlay  # noqa: E402
import catalog_io  # noqa: E402

UNITS = [{"id": "software/a"}, {"id": "self-docs/engine/secret", "content_preview": "internal"}]


def test_save_keeps_private_units_out_of_public_catalog(tmp_path):
    catalog_io.save_catalog(str(tmp_path), {"schema_version": "1.1", "units": UNITS})
    public = json.loads((tmp_path / "catalog.json").read_text(encoding="utf-8"))
    assert [u["id"] for u in public["units"]] == ["software/a"]
    assert public["total_units"] == 1
    assert "internal" not in (tmp_path / "catalog.json").read_text(encoding="utf-8")


def test_load_merges_local_units_back(tmp_path):
    catalog_io.save_catalog(str(tmp_path), {"units": UNITS})
    merged = catalog_io.load_catalog(str(tmp_path))
    assert [u["id"] for u in merged["units"]] == ["software/a", "self-docs/engine/secret"]
    assert merged["total_units"] == 2


def test_removing_last_private_unit_clears_local_catalog(tmp_path):
    catalog_io.save_catalog(str(tmp_path), {"units": UNITS})
    catalog_io.save_catalog(str(tmp_path), {"units": UNITS[:1]})
    assert [u["id"] for u in catalog_io.load_catalog(str(tmp_path))["units"]] == ["software/a"]


def test_alias_overlay_merges_local_file(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "aliases_vi.json").write_text('{"software/a": ["một"]}', encoding="utf-8")
    (tmp_path / "config" / "aliases_vi.local.json").write_text('{"self-docs/x": ["hai"]}', encoding="utf-8")
    assert alias_overlay.load_extra_aliases(str(tmp_path)) == {"software/a": ["một"], "self-docs/x": ["hai"]}


def test_nothing_private_is_tracked_by_git():
    """Repo công khai: chặn self-docs (file, mục lục, alias) lọt lại vào git."""
    try:
        tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("không phải git checkout")
    assert not [p for p in tracked if p.startswith("self-docs/") or ".local." in p]
    for rel in ("catalog.json", os.path.join("config", "aliases_vi.json")):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            assert '"self-docs/' not in f.read(), f"{rel} còn mục self-docs"
