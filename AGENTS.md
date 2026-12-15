# AGENTS.md — immich-deduper

Context and guardrails for AI coding agents and contributors working on `immich-deduper`.

## Language & Style
- Keep all code, comments, commit messages, and documentation in English.
- Match existing module conventions: `src/` uses tabs for indentation; `tests/` uses `unittest` or `pytest`.

## Architecture & Module Map

- **Entry point & Web UI:** `src/app.py` (Dash + Flask-SocketIO server, preloads ResNet152 weights on startup unless `OFFLINE=true`), `src/serve.py` (`/api/img/*`, `/api/chk`), `src/chk.py` (`checkSystem()`).
- **Configuration & Runtime Paths:**
  - `src/conf.py`: Loads `.env` via `dotenv.load_dotenv()` (note: `override=False`), reads `envs` (`PSQL_*`, `QDRANT_URL`, `QDRANT_COLL`, `IMMICH_PATH`, `IMMICH_THUMB`, `DEDUP_DATA`, `OFFLINE`, etc.), and selects compute device (`cuda`, `mps`, or `cpu`; set `ForceCpu=1` to force CPU).
  - `src/rtm.py`: Resolves Immich storage paths (`rtm.pth.normalize()`, `rtm.pth.full()`) against `IMMICH_PATH`, `IMMICH_THUMB`, and external library mappings (`dto.pathLibs`).
- **Database Layer (`src/db/`):**
  - `src/db/__init__.py`: `db.init()` initializes `sets`, `pics`, `vecs`, and `psql`.
  - `src/db/sets.py` & `src/dto.py`: Local SQLite settings store (`<DEDUP_DATA>/sets.db`).
  - `src/db/pics.py`: Local SQLite asset/similarity cache (`<DEDUP_DATA>/pics.db`).
  - `src/db/vecs.py`: Qdrant vector client (`QDRANT_URL`, `QDRANT_COLL`).
  - `src/db/psql.py`: Read/write client for Immich's PostgreSQL database. `psql.detectSchema()` adapts to Immich schema differences across versions (e.g. `asset_exif`, `asset_file`, `album_asset`, `tag_asset`).
  - `src/db/sim.py`: Similarity search & grouping (`searchBy()`), using `db.dto.thMin` and `db.vecs.findSimiliar()`.
- **Feature Extraction (`src/imgs.py`):**
  - `getModel()` loads ResNet152 (`ResNet152_Weights.DEFAULT`) into `<DEDUP_DATA>/models/checkpoints/`.
  - `processVectors()` extracts 2048-D embeddings and upserts them into Qdrant.
- **Immich Mutations & Sidecars (`src/immich.py`, `src/mod/bsh.py`):**
  - `immich.trashByAssets(assets, cur)` soft-deletes assets in Immich PostgreSQL (`status = 'trashed'`, `deletedAt = Now()`).
  - `immich.mergeMetadata(keepAssets, trashAssets, MergeOpts(...), cur)` merges albums, favorites, tags, rating, description, location, and visibility in PostgreSQL, writes `.xmp` sidecars via `exiftool` (`src/mod/bsh.py`), and updates `asset_file` (`sidecar`).

## Key Invariants & Guardrails

1. **Test isolation from local `.env` and `./data/`:**
   - `src/conf.py` calls `dotenv.load_dotenv()` at import time. Tests **must** set `os.environ` (`PSQL_*`, `QDRANT_URL`, `QDRANT_COLL`, `IMMICH_PATH`, `DEDUP_DATA`, etc.) **before** importing `conf`, `db`, `rtm`, or `imgs`, and must point `DEDUP_DATA` to a temporary directory.
2. **E2E tests must use real services:**
   - Do not mock PostgreSQL, Qdrant, or Immich in `tests/e2e/`. They exist to catch real Immich schema and API regressions.
3. **Writable Immich upload path for metadata merge:**
   - `immich.mergeMetadata()` validates write permissions on the kept asset's directory (`rtm.pth.full(asset.originalPath)`) and writes `.xmp` sidecars using `exiftool` (`libimage-exiftool-perl` / `brew install exiftool`).
4. **Soft-delete only:**
   - Deduplication must move duplicates to Immich's Trash (`status = 'trashed'`, `deletedAt IS NOT NULL`), never permanently delete rows or files.

## Test & Verification Commands

### Unit tests (no Docker required)
```bash
python -m unittest -v tests/test_chk_model.py tests/test_path.py
```

### Headless E2E tests (Docker / Colima required)
On macOS with Colima (4 CPUs, 4 GB RAM):
```bash
colima start --cpus 4 --memory 4 --disk 30 --vm-type vz --mount-type virtiofs
```
Start the disposable stack, run the E2E suite, and tear down volumes:
```bash
docker compose -f docker-compose.test.yml up -d --wait
pytest tests/e2e -v
docker compose -f docker-compose.test.yml down -v
```

## Maintenance
- Update this file whenever you add or rename core modules in `src/`, change required environment variables, or modify how tests are executed.
