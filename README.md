# nsp-drop-sorter (v1.1.1 — MIT)

**SHA-256 verified, symlink-safe, zero-overwrite, 1-command reversible folder & desktop drop-zone sorter.**

- **Cryptographic Verification:** Computes SHA-256 before AND after every file move.
- **Symlink & Containment Protection:** Skips symlinks (`skip_symlink`) and verifies every source file resolves directly inside `source_dir` so external targets outside the inbox are never moved.
- **Zero-Overwrite Guarantees (Sort, Undo & Receipts):**
  - Identical duplicates are skipped (`skip_identical`).
  - Colliding names with different content receive a unique non-existing suffix (`name_<hash8>.ext`, `name_<hash8>_2.ext`, ...) — existing files are never overwritten.
  - `undo <receipt.json>` refuses to overwrite any newer or modified file at the original path (`conflict_exists` / `skipped_modified`), leaving both files intact.
  - Receipt writes refuse to overwrite any existing unrelated file at `--receipt <path>` (only updating files stamped with `"tool": "nsp-drop-sorter"`) and stage temp files via unique `NamedTemporaryFile` names so no `.tmp` file is ever clobbered.
- **Automatic Incremental Receipts:** Every non-dry-run sort writes a JSON receipt by default (`<dest>/.nsp_drop_sorter_receipt_latest.json`, or `--receipt <path>`) and flushes it after every move so partial runs remain reversible even if a locked file causes an error.
- **Safe Defaults:** Skips dotfiles, Windows hidden/system files (`desktop.ini`, `thumbs.db`), symlinks, partial downloads (`.crdownload`, `.part`, `.tmp`, `.opdownload`), and its own receipt file unless `--include-hidden` is passed (symlinks are always skipped).
- **Zero Dependencies:** Pure Python 3.10+ standard library.

## Usage
```bash
python -m nsp_drop_sorter.sorter sort ./Inbox --dest ./Organized --dry-run
python -m nsp_drop_sorter.sorter sort ./Inbox --dest ./Organized --receipt sort_receipt.json
python -m nsp_drop_sorter.sorter undo sort_receipt.json
```

*Built by [NorthStar Prime](https://northstarprime.net/software/) · MIT License · AI-assisted engineering; automated test suite verified on Windows.*

## Quick Install on Windows via Scoop

```powershell
scoop bucket add northstarprime https://github.com/andrewwhitecog-tech/scoop-northstarprime
scoop install nsp-drop-sorter
drop-sorter --help
```
