# Development & Testing Guide

This guide covers setting up a local development environment, running unit tests, and running the headless end-to-end (E2E) test suite against a disposable Immich + PostgreSQL + Qdrant stack.

## Prerequisites

- **Python 3.12+**
- **ExifTool** (required for XMP sidecar metadata merge):
  - macOS: `brew install exiftool`
  - Debian/Ubuntu: `sudo apt-get install -y libimage-exiftool-perl`
- **Docker & Docker Compose** (required only for E2E tests)

### Local Python Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pytest requests
```

To run the app locally in development mode:

```bash
python -m src.app
```

*(Note: `src/conf.py` loads `.env` via `dotenv.load_dotenv()` with `override=False`.)*

---

## Unit Tests (No Docker Required)

Unit tests mock external services and do not touch your local `.env` or `./data/`:

```bash
python -m unittest -v tests/test_chk_model.py tests/test_path.py
```

---

## Headless E2E Tests (Docker)

The E2E suite in [tests/e2e/](../tests/e2e/test_e2e_pipeline.py) spins up a self-contained, disposable stack via [docker-compose.test.yml](../docker-compose.test.yml):

| Service | Host Port | Purpose |
| --- | --- | --- |
| `immich-server` | `127.0.0.1:12283` | Real Immich HTTP API + thumbnail generation |
| `immich-postgres` | `127.0.0.1:15432` | Immich PostgreSQL (`immich` / `postgres`) |
| `qdrant` | `127.0.0.1:16333` | Qdrant vector store |
| `immich-redis` | *(internal)* | Immich job queue |

### macOS Setup (Colima)

1. Install Colima, Docker CLI, and Docker Compose:
   ```bash
   brew install colima docker docker-compose
   mkdir -p ~/.docker/cli-plugins
   ln -sfn "$(brew --prefix)/opt/docker-compose/bin/docker-compose" ~/.docker/cli-plugins/docker-compose
   ```
2. Start Colima with Apple virtualization and capped resources:
   ```bash
   colima start --cpus 4 --memory 4 --disk 30 --vm-type vz --mount-type virtiofs
   ```
3. Verify:
   ```bash
   docker compose version
   docker info
   ```

### Running the E2E Suite

```bash
mkdir -p tests/e2e/.tmp_immich_data
docker compose -f docker-compose.test.yml up -d --wait
pytest tests/e2e -v
```

### Manual Smoke Testing (Web UI)

Run the entire disposable environment (Docker stack + seeded Immich users/photos + Deduper web UI) in one command without touching your local `.env` or `./data/`:

```bash
python tests/e2e/smoke.py
```

Then open:
- **Deduper Web UI:** `http://127.0.0.1:8086`
- **Immich Web UI:** `http://127.0.0.1:12283` (onboarding & password change already skipped)
  - Admin: `admin@test.local` / `admin123`
  - User 1: `user1@test.local` / `pass123`
  - User 2: `user2@test.local` / `pass123`

Press `Ctrl+C` when finished—it automatically stops Deduper and tears down all Docker containers and volumes.

### Teardown

Always tear down containers and anonymous volumes when finished:

```bash
docker compose -f docker-compose.test.yml down -v
rm -rf tests/e2e/.tmp_immich_data
```

### Test Isolation Notes

- [tests/e2e/conftest.py](../tests/e2e/conftest.py) sets `PSQL_*`, `QDRANT_*`, `IMMICH_PATH`, and a temporary `DEDUP_DATA` directory in `os.environ` **before** importing any `src` modules, so your local `.env` and `./data/` are never used or modified.
- On Linux/CI, `immich-server` creates upload directories as `root`; `conftest.py` runs `chmod -R a+rwX /data/upload` inside the container after seeding fixtures so the host test runner can write `.xmp` sidecars during metadata merge.

---

## Continuous Integration

Pull requests automatically trigger [.github/workflows/e2e.yml](../.github/workflows/e2e.yml) on `ubuntu-latest`, which installs `libimage-exiftool-perl` and Python dependencies, starts `docker-compose.test.yml`, runs `pytest tests/e2e -v`, prints container logs on failure, and always runs `docker compose -f docker-compose.test.yml down -v`.
