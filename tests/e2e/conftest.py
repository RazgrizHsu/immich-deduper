import io
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
import requests
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
IMMICH_TEST_DATA = REPO_ROOT / "tests" / "e2e" / ".tmp_immich_data"
IMMICH_URL = "http://127.0.0.1:12283"
QDRANT_URL = "http://127.0.0.1:16333"


def _make_textured_image(seed: int, style: str, size: tuple[int, int] = (512, 512)) -> Image.Image:
	"""Generate a deterministic, richly textured RGB image for discriminative ResNet152 embeddings."""
	w, h = size
	rng = np.random.default_rng(seed)
	x = np.linspace(0, 1, w, dtype=np.float32)
	y = np.linspace(0, 1, h, dtype=np.float32)
	xx, yy = np.meshgrid(x, y)

	if style == "landscape":
		r = np.clip(120 + 80 * np.sin(xx * 9.0) + 40 * yy, 0, 255)
		g = np.clip(140 + 70 * np.cos(yy * 7.0) - 30 * xx, 0, 255)
		b = np.clip(180 - 90 * yy + 40 * np.sin((xx + yy) * 6.0), 0, 255)
	elif style == "checker":
		board = (((xx * 10).astype(int) + (yy * 10).astype(int)) % 2) * 160
		r = np.clip(30 + board * 0.3 + rng.normal(0, 18, (h, w)), 0, 255)
		g = np.clip(90 + board * 0.8 + rng.normal(0, 18, (h, w)), 0, 255)
		b = np.clip(170 + (1 - yy) * 60 + rng.normal(0, 18, (h, w)), 0, 255)
	else:  # rings
		dist = np.sqrt((xx - 0.5) ** 2 + (yy - 0.5) ** 2)
		wave = 127 + 120 * np.sin(dist * 45.0)
		r = np.clip(wave, 0, 255)
		g = np.clip(220 * (1 - dist), 0, 255)
		b = np.clip(40 + 180 * xx, 0, 255)

	arr = np.stack([r, g, b], axis=-1).astype(np.uint8)
	img = Image.fromarray(arr, mode="RGB")
	draw = ImageDraw.Draw(img)
	if style == "landscape":
		draw.ellipse([90, 70, 210, 190], fill=(250, 210, 80), outline=(180, 90, 20), width=5)
		draw.polygon([(260, 420), (360, 210), (470, 420)], fill=(70, 110, 75))
		draw.rectangle([40, 320, 190, 450], fill=(160, 75, 65), outline=(240, 240, 240), width=4)
	elif style == "checker":
		for i in range(0, w, 64):
			draw.line([(i, 0), (w - i, h)], fill=(20, 40, 120), width=4)
	else:
		draw.rectangle([160, 160, 352, 352], outline=(255, 255, 255), width=8)
		draw.line([(0, 256), (512, 256)], fill=(20, 20, 20), width=6)
	return img


def _image_to_jpeg_bytes(img: Image.Image, quality: int = 92) -> bytes:
	buf = io.BytesIO()
	img.save(buf, format="JPEG", quality=quality)
	return buf.getvalue()


def _wait_for_http(url: str, timeout: int = 120) -> None:
	deadline = time.time() + timeout
	last_err = None
	while time.time() < deadline:
		try:
			resp = requests.get(url, timeout=3)
			if resp.status_code < 500:
				return
		except Exception as exc:
			last_err = exc
		time.sleep(2)
	raise RuntimeError(f"Service at {url} did not become ready within {timeout}s: {last_err}")


def _immich_login(email: str, password: str) -> str:
	resp = requests.post(
		f"{IMMICH_URL}/api/auth/login",
		json={"email": email, "password": password},
		timeout=10,
	)
	resp.raise_for_status()
	return resp.json()["accessToken"]


def _ensure_admin_token() -> str:
	email = "admin@e2e.local"
	password = "E2eAdminPassword123!"
	resp = requests.post(
		f"{IMMICH_URL}/api/auth/admin-sign-up",
		json={"email": email, "password": password, "name": "E2E Admin"},
		timeout=10,
	)
	if resp.status_code not in (200, 201, 400):
		resp.raise_for_status()
	return _immich_login(email, password)


def _create_user_and_login(admin_token: str, email: str, password: str, name: str) -> tuple[str, str]:
	headers = {"Authorization": f"Bearer {admin_token}"}
	users_resp = requests.get(f"{IMMICH_URL}/api/admin/users", headers=headers, timeout=10)
	users_resp.raise_for_status()
	existing = next((u for u in users_resp.json() if u["email"] == email), None)
	if existing is None:
		create_resp = requests.post(
			f"{IMMICH_URL}/api/admin/users",
			headers=headers,
			json={"email": email, "password": password, "name": name},
			timeout=10,
		)
		create_resp.raise_for_status()
		user_id = create_resp.json()["id"]
	else:
		user_id = existing["id"]
	return user_id, _immich_login(email, password)


def _upload_asset(token: str, filename: str, data: bytes, created_at: str) -> str:
	headers = {"Authorization": f"Bearer {token}"}
	files = {"assetData": (filename, data, "image/jpeg")}
	form = {
		"deviceAssetId": f"e2e-{uuid.uuid4()}",
		"deviceId": "e2e-pytest",
		"fileCreatedAt": created_at,
		"fileModifiedAt": created_at,
	}
	resp = requests.post(f"{IMMICH_URL}/api/assets", headers=headers, files=files, data=form, timeout=30)
	resp.raise_for_status()
	return resp.json()["id"]


def _wait_for_thumbnails(token: str, asset_ids: list[str], timeout: int = 90) -> None:
	headers = {"Authorization": f"Bearer {token}"}
	deadline = time.time() + timeout
	pending = set(asset_ids)
	while pending and time.time() < deadline:
		for aid in list(pending):
			resp = requests.get(f"{IMMICH_URL}/api/assets/{aid}", headers=headers, timeout=10)
			if resp.status_code == 200 and resp.json().get("thumbhash"):
				pending.discard(aid)
		if pending:
			time.sleep(1.5)
	if pending:
		raise TimeoutError(f"Immich did not finish generating thumbnails for {sorted(pending)} within {timeout}s")


@pytest.fixture(scope="session")
def e2e_env(tmp_path_factory):
	"""Set up isolated deduper env vars, wait for Docker services, and seed Immich test data."""
	IMMICH_TEST_DATA.mkdir(parents=True, exist_ok=True)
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

	_wait_for_http(f"{IMMICH_URL}/api/server/ping", timeout=120)
	_wait_for_http(f"{QDRANT_URL}/readyz", timeout=60)

	admin_token = _ensure_admin_token()
	user_a_id, token_a = _create_user_and_login(admin_token, "user_a@e2e.local", "UserAPass123!", "User A")
	user_b_id, token_b = _create_user_and_login(admin_token, "user_b@e2e.local", "UserBPass123!", "User B")

	# Generate 5 synthetic JPEG images: 1 base, 1 exact duplicate, 1 resized copy, 2 unrelated.
	base_img = _make_textured_image(seed=101, style="landscape", size=(512, 512))
	base_bytes = _image_to_jpeg_bytes(base_img, quality=95)
	resized_img = base_img.resize((384, 384), Image.Resampling.BILINEAR)
	resized_bytes = _image_to_jpeg_bytes(resized_img, quality=75)
	unrelated_a_bytes = _image_to_jpeg_bytes(_make_textured_image(seed=202, style="checker"), quality=90)
	unrelated_b_bytes = _image_to_jpeg_bytes(_make_textured_image(seed=303, style="rings"), quality=90)

	base_id = _upload_asset(token_a, "base.jpg", base_bytes, "2024-06-01T10:00:00Z")
	unrelated_a_id = _upload_asset(token_a, "unrelated_a.jpg", unrelated_a_bytes, "2024-06-01T10:01:00Z")

	exact_dup_id = _upload_asset(token_b, "exact_dup.jpg", base_bytes, "2024-06-01T10:02:00Z")
	resized_dup_id = _upload_asset(token_b, "resized_dup.jpg", resized_bytes, "2024-06-01T10:03:00Z")
	unrelated_b_id = _upload_asset(token_b, "unrelated_b.jpg", unrelated_b_bytes, "2024-06-01T10:04:00Z")

	_wait_for_thumbnails(token_a, [base_id, unrelated_a_id])
	_wait_for_thumbnails(token_b, [exact_dup_id, resized_dup_id, unrelated_b_id])

	# On Linux CI, immich-server creates upload dirs as root; make them writable by the host runner for .xmp sidecars.
	subprocess.run(
		["docker", "compose", "-f", str(REPO_ROOT / "docker-compose.test.yml"), "exec", "-T", "immich-server", "chmod", "-R", "a+rwX", "/data/upload"],
		check=False,
	)

	# Seed metadata on exact_dup (User B): add to album, mark favorite, set rating=5.
	album_resp = requests.post(
		f"{IMMICH_URL}/api/albums",
		headers={"Authorization": f"Bearer {token_b}"},
		json={"albumName": "E2E Vacation", "assetIds": [exact_dup_id]},
		timeout=10,
	)
	album_resp.raise_for_status()
	album_id = album_resp.json()["id"]

	meta_resp = requests.put(
		f"{IMMICH_URL}/api/assets/{exact_dup_id}",
		headers={"Authorization": f"Bearer {token_b}"},
		json={"isFavorite": True, "rating": 5},
		timeout=10,
	)
	meta_resp.raise_for_status()

	if str(SRC_DIR) not in sys.path:
		sys.path.insert(0, str(SRC_DIR))

	import db

	db.init()

	yield {
		"immich_url": IMMICH_URL,
		"user_a_id": user_a_id,
		"user_b_id": user_b_id,
		"token_a": token_a,
		"token_b": token_b,
		"album_id": album_id,
		"album_name": "E2E Vacation",
		"assets": {
			"base": base_id,
			"exact_dup": exact_dup_id,
			"resized_dup": resized_dup_id,
			"unrelated_a": unrelated_a_id,
			"unrelated_b": unrelated_b_id,
		},
	}

	db.close()
