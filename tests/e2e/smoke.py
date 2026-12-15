"""Single-command disposable smoke test environment: starts Docker, seeds Immich, and launches Deduper UI."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent
if str(E2E_DIR) not in sys.path:
	sys.path.insert(0, str(E2E_DIR))

from seed import (
	ADMIN_EMAIL,
	ADMIN_PASS,
	IMMICH_TEST_DATA,
	IMMICH_URL,
	QDRANT_URL,
	REPO_ROOT,
	USER1_EMAIL,
	USER1_PASS,
	USER2_EMAIL,
	USER2_PASS,
	seed_immich,
)


def main() -> int:
	compose_file = str(REPO_ROOT / "docker-compose.test.yml")
	IMMICH_TEST_DATA.mkdir(parents=True, exist_ok=True)

	print("[smoke] Starting disposable Docker stack (Immich + PostgreSQL + Qdrant)...")
	subprocess.run(["docker", "compose", "-f", compose_file, "up", "-d", "--wait"], check=True)

	print("[smoke] Seeding Immich test users and sample photos...")
	seed_immich()

	dedup_data = Path(tempfile.mkdtemp(prefix="deduper_smoke_"))
	local_weights = REPO_ROOT / "data" / "models" / "checkpoints" / "resnet152-f82ba261.pth"
	if local_weights.exists():
		ckpt_dir = dedup_data / "models" / "checkpoints"
		ckpt_dir.mkdir(parents=True, exist_ok=True)
		shutil.copy2(local_weights, ckpt_dir / local_weights.name)

	env = os.environ.copy()
	env.update({
		"PSQL_HOST": "127.0.0.1",
		"PSQL_PORT": "15432",
		"PSQL_DB": "immich",
		"PSQL_USER": "postgres",
		"PSQL_PASS": "postgres_test_password",
		"QDRANT_URL": QDRANT_URL,
		"QDRANT_COLL": "deduper_smoke",
		"IMMICH_PATH": str(IMMICH_TEST_DATA),
		"DEDUP_DATA": str(dedup_data),
		"OFFLINE": "true",
		"IS_DEV": "false",
	})

	print("\n============================================================")
	print("  Deduper Web UI : http://127.0.0.1:8086")
	print(f"  Immich Web UI  : {IMMICH_URL}")
	print(f"    Admin        : {ADMIN_EMAIL} / {ADMIN_PASS}")
	print(f"    User 1       : {USER1_EMAIL} / {USER1_PASS}")
	print(f"    User 2       : {USER2_EMAIL} / {USER2_PASS}")
	print("  Press Ctrl+C to stop and tear down the disposable stack.")
	print("============================================================\n")

	proc = subprocess.Popen([sys.executable, "-m", "src.app"], cwd=str(REPO_ROOT), env=env)
	try:
		return proc.wait()
	except KeyboardInterrupt:
		print("\n[smoke] Shutting down Deduper and tearing down Docker stack...")
		proc.terminate()
		proc.wait(timeout=10)
		return 0
	finally:
		subprocess.run(["docker", "compose", "-f", compose_file, "down", "-v"], check=False)
		shutil.rmtree(dedup_data, ignore_errors=True)
		shutil.rmtree(IMMICH_TEST_DATA, ignore_errors=True)


if __name__ == "__main__":
	raise SystemExit(main())
