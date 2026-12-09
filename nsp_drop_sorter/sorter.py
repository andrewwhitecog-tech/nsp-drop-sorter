"""SHA-256 verified, symlink-safe, zero-overwrite, reversible file organizer (stdlib-only, MIT)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

DEFAULT_TAXONOMY: dict[str, tuple[str, ...]] = {
    "Images": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp", ".tif", ".tiff"),
    "Video": (".mp4", ".mkv", ".mov", ".webm", ".avi"),
    "Audio": (".mp3", ".wav", ".flac", ".ogg", ".m4a"),
    "Documents": (".pdf", ".md", ".txt", ".docx", ".xlsx", ".csv", ".pptx"),
    "Archives": (".zip", ".7z", ".tar", ".gz", ".rar"),
    "Code": (".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml", ".toml", ".sh", ".ps1"),
}

SKIP_FILENAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
PARTIAL_SUFFIXES = {".crdownload", ".part", ".tmp", ".opdownload", ".partial"}
DEFAULT_RECEIPT_NAME = ".nsp_drop_sorter_receipt_latest.json"
RECEIPT_TOOL_TAG = "nsp-drop-sorter"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_extension(ext: str, taxonomy: Mapping[str, tuple[str, ...]] = DEFAULT_TAXONOMY) -> str:
    low = ext.lower()
    for bucket, exts in taxonomy.items():
        if low in exts:
            return bucket
    return "Other"


def _is_hidden_or_system(path: Path) -> bool:
    name_low = path.name.lower()
    if path.name.startswith(".") or name_low in SKIP_FILENAMES:
        return True
    if path.suffix.lower() in PARTIAL_SUFFIXES:
        return True
    try:
        st = path.lstat()
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
            return True
    except OSError:
        return False
    return False


def _ensure_safe_receipt_target(receipt_path: Path) -> None:
    """Refuse to overwrite any existing file that is not an nsp-drop-sorter receipt."""
    if not receipt_path.exists() and not receipt_path.is_symlink():
        return
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise FileExistsError(f"Refusing to overwrite non-regular receipt target: {receipt_path}")
    try:
        existing = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FileExistsError(f"Refusing to overwrite unrelated existing file at receipt path: {receipt_path}") from exc
    if not isinstance(existing, dict) or existing.get("tool") != RECEIPT_TOOL_TAG:
        raise FileExistsError(f"Refusing to overwrite non-{RECEIPT_TOOL_TAG} JSON file at receipt path: {receipt_path}")


def _write_receipt_atomic(receipt_path: Path, payload: dict) -> None:
    _ensure_safe_receipt_target(receipt_path)
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=str(receipt_path.parent),
            prefix=".nsp_drop_sorter_",
            suffix=".tmp",
            encoding="utf-8",
            newline="\n",
            delete=False,
        ) as tf:
            tmp_path = Path(tf.name)
            tf.write(json.dumps(payload, indent=2) + "\n")
        os.replace(tmp_path, receipt_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _choose_non_overwriting_target(target_dir: Path, item: Path, src_hash: str) -> tuple[str, Path]:
    """Return ('skip_identical', existing_path) or ('move', unique_non_existing_path)."""
    base = target_dir / item.name
    if not base.exists() and not base.is_symlink():
        return "move", base
    if base.is_file() and not base.is_symlink() and sha256_file(base) == src_hash:
        return "skip_identical", base

    counter = 1
    while True:
        suffix_tag = f"_{src_hash[:8]}" if counter == 1 else f"_{src_hash[:8]}_{counter}"
        candidate = target_dir / f"{item.stem}{suffix_tag}{item.suffix}"
        if not candidate.exists() and not candidate.is_symlink():
            return "move", candidate
        if candidate.is_file() and not candidate.is_symlink() and sha256_file(candidate) == src_hash:
            return "skip_identical", candidate
        counter += 1


def sort_folder(
    source_dir: Path,
    dest_dir: Path,
    *,
    dry_run: bool = False,
    receipt_path: Path | None = None,
    no_receipt: bool = False,
    include_hidden: bool = False,
    taxonomy: Mapping[str, tuple[str, ...]] = DEFAULT_TAXONOMY,
) -> dict:
    src_root = source_dir.resolve()
    dst_root = dest_dir.resolve()
    active_receipt: Path | None = None
    if not no_receipt:
        if receipt_path is not None:
            active_receipt = receipt_path.resolve()
        elif not dry_run:
            active_receipt = (dst_root / DEFAULT_RECEIPT_NAME).resolve()
    if active_receipt is not None:
        # Validate BEFORE moving any file so we fail fast on an unrelated existing file!
        _ensure_safe_receipt_target(active_receipt)

    actions: list[dict] = []

    def _build_receipt() -> dict:
        return {
            "tool": RECEIPT_TOOL_TAG,
            "version": "1.1.1",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "source_dir": str(src_root),
            "dest_dir": str(dst_root),
            "dry_run": dry_run,
            "receipt_path": str(active_receipt) if active_receipt else None,
            "count": len(actions),
            "actions": actions,
        }

    try:
        for item in sorted(src_root.iterdir()):
            if item.is_symlink():
                actions.append({"action": "skip_symlink", "src": str(item)})
                continue
            if not item.is_file():
                continue
            item_res = item.resolve()
            # Strict containment guard: never move any file outside source_dir
            if item_res.parent != src_root:
                actions.append({"action": "skip_outside_source", "src": str(item)})
                continue
            if active_receipt is not None and item_res == active_receipt:
                continue
            if not include_hidden and _is_hidden_or_system(item):
                actions.append({"action": "skip_hidden_or_partial", "src": str(item_res)})
                continue
            bucket = classify_extension(item.suffix, taxonomy)
            target_dir = dst_root / bucket
            try:
                src_hash = sha256_file(item_res)
                decision, target = _choose_non_overwriting_target(target_dir, item_res, src_hash)
                if decision == "skip_identical":
                    actions.append({
                        "action": "skip_identical",
                        "bucket": bucket,
                        "src": str(item_res),
                        "dst": str(target),
                        "sha256": src_hash,
                    })
                    continue

                status = "planned" if dry_run else "moved"
                if not dry_run:
                    target_dir.mkdir(parents=True, exist_ok=True)
                    if target.exists() or target.is_symlink():
                        raise FileExistsError(f"Refusing to overwrite existing destination: {target}")
                    shutil.move(str(item_res), str(target))
                    dst_hash = sha256_file(target)
                    if dst_hash != src_hash:
                        raise RuntimeError(f"SHA-256 mismatch after move: {item_res} -> {target}")

                actions.append({
                    "action": status,
                    "bucket": bucket,
                    "src": str(item_res),
                    "dst": str(target),
                    "sha256": src_hash,
                })
                if active_receipt is not None and not dry_run:
                    _write_receipt_atomic(active_receipt, _build_receipt())
            except OSError as exc:
                actions.append({
                    "action": "error_skipped",
                    "bucket": bucket,
                    "src": str(item_res),
                    "error": str(exc),
                })
                if active_receipt is not None and not dry_run:
                    _write_receipt_atomic(active_receipt, _build_receipt())
    finally:
        if active_receipt is not None:
            _write_receipt_atomic(active_receipt, _build_receipt())

    return _build_receipt()


def undo_receipt(receipt_path: Path) -> dict:
    data = json.loads(receipt_path.read_text(encoding="utf-8"))
    restored = 0
    conflicts: list[dict] = []
    modified: list[dict] = []
    missing: list[dict] = []

    for row in reversed(data.get("actions", [])):
        if row.get("action") != "moved":
            continue
        src = Path(row["src"])
        dst = Path(row["dst"])
        if dst.is_symlink() or not dst.is_file():
            missing.append({"src": str(src), "dst": str(dst)})
            continue
        if sha256_file(dst) != row["sha256"]:
            modified.append({"src": str(src), "dst": str(dst), "reason": "destination_modified"})
            continue
        if src.exists() or src.is_symlink():
            conflicts.append({"src": str(src), "dst": str(dst), "reason": "conflict_exists"})
            continue
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(src))
        if sha256_file(src) != row["sha256"]:
            raise RuntimeError(f"SHA-256 mismatch on restore: {src}")
        restored += 1

    return {
        "restored": restored,
        "skipped_conflicts": conflicts,
        "skipped_modified": modified,
        "skipped_missing": missing,
        "receipt": str(receipt_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="drop-sorter", description="SHA-256 verified symlink-safe zero-overwrite reversible folder sorter.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_sort = sub.add_parser("sort")
    p_sort.add_argument("source", type=Path)
    p_sort.add_argument("--dest", type=Path, required=True)
    p_sort.add_argument("--dry-run", action="store_true")
    p_sort.add_argument("--receipt", type=Path, default=None)
    p_sort.add_argument("--no-receipt", action="store_true")
    p_sort.add_argument("--include-hidden", action="store_true")

    p_undo = sub.add_parser("undo")
    p_undo.add_argument("receipt", type=Path)

    args = parser.parse_args(argv)
    if args.cmd == "sort":
        res = sort_folder(
            args.source,
            args.dest,
            dry_run=args.dry_run,
            receipt_path=args.receipt,
            no_receipt=args.no_receipt,
            include_hidden=args.include_hidden,
        )
        print(json.dumps(res, indent=2))
    else:
        res = undo_receipt(args.receipt)
        print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
