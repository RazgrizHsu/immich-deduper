# Headless E2E Test Suite Plan

## Progress

- [x] **Step 0 — Local Lightweight Docker Setup (macOS / Colima)**
  - Linked `docker-compose` CLI plugin (`Docker Compose version 5.8.1`).
  - Started Colima (`--cpus 4 --memory 4 --disk 30 --vm-type vz --mount-type virtiofs`).
  - Verified `docker info` (`29.5.2 (linux/aarch64)`).
- [x] **Step 1 — Plan & Review** (this document)
- [x] **Step 2 — AI Agent Context & Maintainability Docs (`AGENTS.md`)**
- [x] **Step 3 — Disposable Stack, Fixture Generator & 3 E2E Tests**
- [x] **Step 4 — PR-Only GitHub Actions Workflow (`.github/workflows/e2e.yml`)**

---

## Design & Constraints

- **No browser automation:** No Playwright, Selenium, or UI clicking.
- **Real services only:** Real disposable PostgreSQL, Qdrant, and Immich server instances via Docker Compose.
- **Isolated from local environment:** Tests set `os.environ` before importing `src` modules (`conf.py` uses `dotenv.load_dotenv()` with `override=False`), and point `DEDUP_DATA` to a temporary directory (`tmp_path`) so local `.env` and `./data` are never read or modified.

---

## 1. Headless Backend Execution Strategy

`immich-deduper` exposes its pipeline through Python service modules (called by Dash/Socket.IO callbacks). The E2E suite will invoke those real backend functions directly:

1. **Initialize & Detect Schema:** `db.init()` connects to disposable PostgreSQL, Qdrant, and temp SQLite (`sets.db`, `pics.db`), and runs `psql.detectSchema()`.
2. **Fetch (Multi-User):** `db.psql.fetchUsers()` followed by `db.psql.fetchAssets(usr, onUpdate=...)` for both test users.
3. **Vectorize:** `db.pics.getAllNonVector()` followed by `imgs.processVectors(assets, photoQ, ...)` to compute ResNet152 embeddings and upsert them into Qdrant.
4. **Similarity Search:** `db.sim.searchBy(None, ...)` with `db.dto.thMin` configured to group exact and resized duplicates while leaving unrelated photos ungrouped.
5. **Metadata Merge & Soft-Delete:** Inside `db.psql.mkConn()`, execute:
   - `immich.mergeMetadata(keepAssets, trashAssets, MergeOpts(...), cur)`
   - `immich.trashByAssets(trashAssets, cur)`
   - `conn.commit()`
   - Local cleanup via `db.pics.deleteBy(...)`, `db.pics.setResolveBy(...)`, and `immich.cleanupXmpBak(...)`.
   - *Note:* `mergeMetadata()` writes `.xmp` sidecar files via `exiftool` (`mod/bsh.py`) next to the kept asset's `IMMICH_PATH` file and updates `asset_file` (`sidecar`), so the Immich upload directory must be writable by the test process.

---

## 2. Disposable Docker Environment (`docker-compose.test.yml`)

A self-contained compose stack on an isolated bridge network with compose-managed volumes (cleaned up on teardown via `docker compose -f docker-compose.test.yml down -v`):

| Service | Image | Purpose & Ports |
| --- | --- | --- |
| `immich-postgres` | `ghcr.io/immich-app/postgres:14-vectorchord0.3.0-pgvectors0.2.0` | Immich PostgreSQL (`15432:5432`, `pg_isready` healthcheck) |
| `immich-redis` | `redis:7-alpine` | Immich job queue (`redis-cli ping` healthcheck) |
| `immich-server` | Pinned `ghcr.io/immich-app/immich-server:<pinned-tag>` | Real Immich HTTP API + thumbnail generation (`12283:2283`, `/api/server/ping` healthcheck, shared upload mount) |
| `qdrant` | `qdrant/qdrant:v1.20.0` | Vector database (`16333:6333`) |

`immich-machine-learning` is omitted to keep memory usage well within the 4 GB Colima cap.

---

## 3. Synthetic Fixture Generator & Immich API Seeding

A session-scoped fixture in `tests/e2e/conftest.py` will:

1. Wait for Immich `/api/server/ping`, create the initial admin via `/api/auth/admin-sign-up`, and log in.
2. Create two test users (`user_a`, `user_b`) via `/api/admin/users` and obtain their auth tokens.
3. Generate **5 synthetic JPEG images** in code (`PIL` + `numpy` textured/patterned scenes so ResNet152 produces discriminative embeddings):
   - **User A:** `base.jpg` (512×512 structured pattern), `unrelated_a.jpg` (distinct pattern/palette).
   - **User B:** `exact_dup.jpg` (byte-identical copy of `base.jpg`), `resized_dup.jpg` (384×384 JPEG re-encoded copy at quality 75), `unrelated_b.jpg` (distinct pattern/palette).
4. Upload all 5 assets via `POST /api/assets`, add `exact_dup.jpg` to an album (`POST /api/albums`), mark it favorite and set a rating (`PUT /api/assets/{id}`), and poll `GET /api/assets/{id}` until Immich finishes generating thumbnails.

---

## 4. Minimal E2E Test Scope (`tests/e2e/test_e2e_pipeline.py`)

1. **`test_cross_user_detection`:** Fetch both users, vectorize in Qdrant, and verify `exact_dup.jpg` + `resized_dup.jpg` group with `base.jpg` while `unrelated_a.jpg` and `unrelated_b.jpg` remain ungrouped.
2. **`test_safe_deletion_and_metadata_merge`:** Merge album/favorite/rating from `exact_dup.jpg` onto `base.jpg` and soft-delete `exact_dup.jpg`. Verify `base.jpg` retains the merged metadata (in PostgreSQL and `.xmp` sidecar) and `exact_dup.jpg` is in Immich's Trash (`status = 'trashed'`, `deletedAt IS NOT NULL`), not purged.
3. **`test_immich_integrity_after_dedup`:** Query the real Immich HTTP API for both users' timelines, albums, and Trash to confirm Immich loads cleanly without errors.

---

## 5. PR-Only GitHub Actions Workflow (`.github/workflows/e2e.yml`)

- Triggered only on `pull_request`.
- `ubuntu-latest`, `timeout-minutes: 20`, `permissions: { contents: read }`, per-PR concurrency (`cancel-in-progress: true`).
- `actions/checkout@v7` and `actions/setup-python@v7` (Python 3.12 with pip cache).
- Install `libimage-exiftool-perl`, `requirements.txt`, `pytest`, and `requests`.
- Run `docker compose -f docker-compose.test.yml up -d --wait`, execute `pytest tests/e2e -v`, print last 100 lines of container logs on failure, and always run `docker compose -f docker-compose.test.yml down -v`.

---

## 6. AI Agent Context & Maintainability Docs (`AGENTS.md`)

Add a concise `AGENTS.md` at the repository root so future contributors and AI coding agents have immediate, accurate context without re-discovering the codebase:

- **Architecture & Module Map:** Entry point (`src/app.py`), config/env loading (`src/conf.py`, `src/rtm.py`), database layers (`src/db/psql.py`, `src/db/vecs.py`, `src/db/pics.py`, `src/db/sets.py`, `src/db/sim.py`), Immich mutations & XMP sidecars (`src/immich.py`, `src/mod/bsh.py`), and ML vectorization (`src/imgs.py`).
- **Key Invariants & Guardrails:**
  - `conf.py` loads `.env` with `override=False`; tests must inject env vars before importing `src` modules and use isolated `DEDUP_DATA` paths.
  - PostgreSQL schema compatibility (`psql.detectSchema()`) and Immich soft-delete / metadata-merge / XMP sidecar conventions.
- **Test & Verification Commands:** How to run unit tests (`tests/test_*.py`), how to spin up `docker-compose.test.yml` (including Colima on macOS) and run `pytest tests/e2e -v`, and how to tear down cleanly (`down -v`).
- **Coding & Documentation Conventions:** English-only code/comments/docs, no mocked DBs in `tests/e2e`, and keeping `AGENTS.md` updated when adding modules, env vars, or test suites.
