import os
import shutil
import sys
from pathlib import Path

import pytest

E2E_DIR = Path(__file__).resolve().parent
if str(E2E_DIR) not in sys.path:
	sys.path.insert(0, str(E2E_DIR))

from seed import IMMICH_TEST_DATA, QDRANT_URL, REPO_ROOT, seed_immich

SRC_DIR = REPO_ROOT / "src"


@pytest.fixture(scope="session")
def e2e_env(tmp_path_factory):
	"""Set up isolated deduper env vars, wait for Docker services, and seed Immich test data."""
	dedup_data = tmp_path_factory.mktemp("dedup_data")

	# Reuse already-downloaded ResNet152 weights if present locally so tests stay fast.
	local_weights = REPO_ROOT / "data" / "models" / "checkpoints" / "resnet152-f82ba261.pth"
	if local_weights.exists():
		ckpt_dir = dedup_data / "models" / "checkpoints"
		ckpt_dir.mkdir(parents=True, exist_ok=True)
		shutil.copy2(local_weights, ckpt_dir / local_weights.name)

	# Inject env vars BEFORE importing any src modules (conf.py calls dotenv.load_dotenv(override=False)).
	os.environ["PSQL_HOST"] = "127.0.0.1"
	os.environ["PSQL_PORT"] = "15432"
	os.environ["PSQL_DB"] = "immich"
	os.environ["PSQL_USER"] = "postgres"
	os.environ["PSQL_PASS"] = "postgres_test_password"
	os.environ["QDRANT_URL"] = QDRANT_URL
	os.environ["QDRANT_COLL"] = "deduper_e2e"
	os.environ["IMMICH_PATH"] = str(IMMICH_TEST_DATA)
	os.environ["DEDUP_DATA"] = str(dedup_data)
	os.environ["OFFLINE"] = "true"
	os.environ["IS_DEV"] = "false"

	seeded = seed_immich()

	if str(SRC_DIR) not in sys.path:
		sys.path.insert(0, str(SRC_DIR))

	import db

	db.init()
	yield seeded
	db.close()
