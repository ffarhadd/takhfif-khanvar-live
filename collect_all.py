#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""جمع‌آوری ترتیبی تخفیف‌ها؛ نتیجهٔ هر فروشگاه بلافاصله در فایل داده ثبت می‌شود."""
from datetime import datetime, timezone
from pathlib import Path
import importlib.util
import json
import traceback
import subprocess
import os

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("collector_server", ROOT / "server.py")
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)
OUT = ROOT / "products.json"
ORDER = ("ofogh", "shahrvand", "okala", "etka")


def now():
    return datetime.now(timezone.utc).isoformat()


def save(stores):
    products = [
        product
        for key in ORDER
        for product in stores.get(key, {}).get("products", [])
    ]
    output = {
        "schemaVersion": 1,
        "updatedAt": now(),
        "products": products,
        "stores": stores,
        "summary": {
            key: {
                "ok": bool(stores.get(key, {}).get("ok")),
                "partial": bool(stores.get(key, {}).get("partial")),
                "count": len(stores.get(key, {}).get("products", [])),
                "pages": stores.get(key, {}).get("pages", 0),
                "updatedAt": stores.get(key, {}).get("updatedAt"),
                "error": stores.get(key, {}).get("error", ""),
            }
            for key in ORDER
        },
    }
    temp = OUT.with_suffix(".json.tmp")
    temp.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(OUT)
    print(f"Checkpoint saved: {len(products)} products total", flush=True)


def publish_checkpoint(stores, key):
    # Merge only the store refreshed by this run into the latest main snapshot.
    # This avoids products.json rebase conflicts and preserves other stores.
    last_error = None
    for attempt in range(1, 6):
        subprocess.run(["git", "fetch", "origin", "main"], cwd=ROOT, check=True)
        remote_text = subprocess.run(
            ["git", "show", "origin/main:products.json"],
            cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True
        ).stdout
        remote_data = json.loads(remote_text)
        remote_stores = remote_data.get("stores", {})
        remote_stores[key] = stores.get(key, {})
        stores.clear()
        stores.update(remote_stores)

        subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=ROOT, check=True)
        save(stores)
        subprocess.run(["git", "add", "products.json"], cwd=ROOT, check=True)
        changed = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if changed.returncode == 0:
            print("No new store data to publish.", flush=True)
            return

        subprocess.run(
            ["git", "commit", "-m", "Progressive product data update"],
            cwd=ROOT, check=True
        )
        pushed = subprocess.run(
            ["git", "push", "origin", "HEAD:main"], cwd=ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        if pushed.returncode == 0:
            print("Checkpoint published to main branch.", flush=True)
            return
        last_error = pushed.stdout
        print(f"Push attempt {attempt} failed; merging latest store data again.", flush=True)

    raise RuntimeError(f"Could not publish checkpoint after merging latest main: {last_error}")

def main():
    previous = {"stores": {}}
    if OUT.exists():
        try:
            previous = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"Could not read previous snapshot: {exc}", flush=True)

    stores = previous.get("stores", {})
    requested_store = os.environ.get("STORE_KEY", "").strip()
    if requested_store and requested_store not in ORDER:
        raise SystemExit(f"Unknown STORE_KEY: {requested_store}")
    selected = (requested_store,) if requested_store else ORDER
    print("Sequential collection order: " + " -> ".join(selected), flush=True)

    for index, key in enumerate(selected, start=1):
        print(f"[{index}/{len(ORDER)}] Starting {collector.LABELS[key]}", flush=True)
        started = now()
        previous_store = json.loads(json.dumps(stores.get(key) or {}))
        def checkpoint(products, pages, errors):
            # Keep the last complete snapshot visible while this refresh is incomplete.
            old = stores.get(key) or {}
            visible = []
            seen = set()
            for item in (old.get("products", []) + products):
                item_key = (item.get("source", ""), item.get("name", ""))
                if item_key in seen:
                    # Prefer the newest page's values (prices may have changed).
                    for pos in range(len(visible) - 1, -1, -1):
                        if (visible[pos].get("source", ""), visible[pos].get("name", "")) == item_key:
                            visible[pos] = item
                            break
                else:
                    seen.add(item_key)
                    visible.append(item)
            stores[key] = {
                "ok": False,
                "partial": True,
                "store": key,
                "storeName": collector.LABELS[key],
                "pages": int(pages),
                "products": visible,
                "count": len(visible),
                "refreshCount": len(products),
                "errors": errors[:12],
                "error": "؛ ".join(errors[:2]) if errors else "",
                "updatedAt": now(),
                "startedAt": started,
            }
            # Save the in-progress snapshot only in the runner. The published
            # products.json remains untouched until this store finishes successfully.
            save(stores)
            print(f"{key}: page {pages} saved locally; previous published site remains live — {len(products)} products", flush=True)

        try:
            products, pages, errors = collector.COLLECTORS[key](progress=checkpoint)
            result = {
                "ok": not bool(errors),
                "partial": bool(errors),
                "store": key,
                "storeName": collector.LABELS[key],
                "pages": int(pages),
                "products": products,
                "count": len(products),
                "errors": errors[:12],
                "error": "؛ ".join(errors[:2]) if errors else "",
                "updatedAt": now(),
                "startedAt": started,
            }
            if result["ok"]:
                stores[key] = result
                print(f"{key}: COMPLETE — {len(products)} products / {pages} pages", flush=True)
            elif previous_store.get("products"):
                previous_store["lastAttemptAt"] = result["updatedAt"]
                previous_store["lastAttemptError"] = result["error"] or "Incomplete collection"
                stores[key] = previous_store
                print(f"{key}: PARTIAL attempt; kept previous snapshot", flush=True)
            else:
                stores[key] = result
                print(f"{key}: PARTIAL — {len(products)} products / {pages} pages", flush=True)
        except Exception as exc:
            message = str(exc)
            if previous_store.get("products"):
                previous_store["lastAttemptAt"] = now()
                previous_store["lastAttemptError"] = message
                stores[key] = previous_store
                print(f"{key}: FAILED; kept previous snapshot: {message}", flush=True)
            else:
                stores[key] = {
                    "ok": False, "partial": False, "store": key,
                    "storeName": collector.LABELS[key], "pages": 0,
                    "products": [], "count": 0, "errors": [message],
                    "error": message, "updatedAt": now(), "startedAt": started,
                }
                print(f"{key}: FAILED: {message}", flush=True)
            print(traceback.format_exc(limit=2), flush=True)

        # Save after each store so a later store failure cannot erase earlier results.
        save(stores)
        publish_checkpoint(stores, key)

    print("All store attempts finished.", flush=True)


if __name__ == "__main__":
    main()
