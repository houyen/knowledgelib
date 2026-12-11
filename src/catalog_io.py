#!/usr/bin/env python3
"""
Tách phần riêng tư (self-docs/) khỏi các file được đưa lên GitHub.

`self-docs/` chỉ tồn tại trên máy (gitignored). Mục lục và alias của nó cũng phải nằm ở file local:

    catalog.json            -> công khai
    catalog.local.json      -> self-docs, gitignored
    config/aliases_vi.json        -> công khai
    config/aliases_vi.local.json  -> self-docs, gitignored

Mọi chỗ đọc/ghi catalog phải đi qua load_catalog / save_catalog.
"""

import json
import os

PRIVATE_PREFIX = "self-docs/"
CATALOG_NAME = "catalog.json"
LOCAL_CATALOG_NAME = "catalog.local.json"


def is_private(unit_id: str) -> bool:
    return str(unit_id or "").startswith(PRIVATE_PREFIX)


def _write_json(path: str, data, indent: int = 2) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
        f.write("\n")
    os.replace(tmp, path)


def load_catalog(repo_dir: str) -> dict:
    """catalog.json gộp thêm catalog.local.json (nếu có); trùng id thì bản local thắng."""
    with open(os.path.join(repo_dir, CATALOG_NAME), "r", encoding="utf-8") as f:
        catalog = json.load(f)
    local_path = os.path.join(repo_dir, LOCAL_CATALOG_NAME)
    if os.path.exists(local_path):
        with open(local_path, "r", encoding="utf-8") as f:
            local = json.load(f).get("units", [])
        ids = {u.get("id") for u in local}
        catalog["units"] = [u for u in catalog.get("units", []) if u.get("id") not in ids] + local
        catalog["total_units"] = len(catalog["units"])
    return catalog


def save_catalog(repo_dir: str, catalog: dict) -> None:
    """Ghi phần công khai vào catalog.json, phần self-docs vào catalog.local.json."""
    units = catalog.get("units", [])
    private = [u for u in units if is_private(u.get("id"))]
    public = [u for u in units if not is_private(u.get("id"))]
    # Ghi local trước: nếu dừng giữa chừng thì không mất mục nào.
    local_path = os.path.join(repo_dir, LOCAL_CATALOG_NAME)
    if private or os.path.exists(local_path):
        _write_json(local_path, {"units": private})
    _write_json(os.path.join(repo_dir, CATALOG_NAME), {**catalog, "total_units": len(public), "units": public})
