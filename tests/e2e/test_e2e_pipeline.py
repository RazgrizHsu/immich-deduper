import os
import requests


def _noop_progress(*_args, **_kwargs):
	return None


def _never_cancel() -> bool:
	return False


def test_cross_user_detection(e2e_env):
	"""Fetch both users, vectorize in Qdrant, and verify duplicates group across users."""
	import db
	import imgs
	from conf import ks

	users = db.psql.fetchUsers()
	user_ids = {u.id for u in users}
	assert e2e_env["user_a_id"] in user_ids
	assert e2e_env["user_b_id"] in user_ids

	for usr in users:
		if usr.id in (e2e_env["user_a_id"], e2e_env["user_b_id"]):
			assets = db.psql.fetchAssets(usr, onUpdate=_noop_progress)
			with db.pics.mkConn() as conn:
				cur = conn.cursor()
				for asset in assets:
					db.pics.saveBy(asset, cur)
				conn.commit()

	assert db.pics.count() == 5

	non_vec = db.pics.getAllNonVector()
	assert len(non_vec) == 5

	proc = imgs.processVectors(non_vec, ks.db.thumbnail, _noop_progress, _never_cancel)
	assert proc.erro == 0
	assert proc.done == 5
	assert db.pics.count(vectored=1) == 5

	# Configure similarity search to group exact + resized duplicates while excluding unrelated photos.
	db.dto.thMin = 0.85
	db.dto.simLess = 0
	db.dto.muod.on = False

	base_asset = db.pics.getById(e2e_env["assets"]["base"])
	exact_dup_asset = db.pics.getById(e2e_env["assets"]["exact_dup"])

	# Verify exact duplicate matches directly at high threshold (not only transitively via resized_dup).
	direct_hits = db.vecs.findSimiliar([base_asset.autoId], 0.99)[base_asset.autoId]
	direct_hit_aids = {h.aid for h in direct_hits if not h.isSelf}
	assert exact_dup_asset.autoId in direct_hit_aids, "Expected exact duplicate to match directly without hit.score > 1.0 filtering"

	result = db.sim.searchBy(base_asset, _noop_progress, _never_cancel)
	assert result.groups, "Expected similarity search to find at least one duplicate group"

	grouped_ids = {a.id for a in db.pics.getSimAssets(base_asset.autoId, incGroup=True)}
	assert e2e_env["assets"]["base"] in grouped_ids
	assert e2e_env["assets"]["exact_dup"] in grouped_ids
	assert e2e_env["assets"]["resized_dup"] in grouped_ids
	assert e2e_env["assets"]["unrelated_a"] not in grouped_ids
	assert e2e_env["assets"]["unrelated_b"] not in grouped_ids


def test_safe_deletion_and_metadata_merge(e2e_env):
	"""Merge album, favorite, and rating from duplicate onto kept photo and soft-delete duplicate."""
	import db
	import immich
	import rtm
	from mod import bsh

	keep_asset = db.pics.getById(e2e_env["assets"]["base"])
	trash_asset = db.pics.getById(e2e_env["assets"]["exact_dup"])
	assert keep_asset is not None
	assert trash_asset is not None

	opts = immich.MergeOpts(albums=True, favorites=True, rating=True)
	xmp_infos = []
	with db.psql.mkConn() as conn:
		with conn.cursor() as cur:
			merge_res = immich.mergeMetadata([keep_asset], [trash_asset], opts, cur)
			xmp_infos.extend(merge_res.get("xmpInfos", []))
			trashed_rows = immich.trashByAssets([trash_asset], cur)
			assert trashed_rows == 1
			conn.commit()

	db.pics.deleteBy([trash_asset])
	db.pics.setResolveBy([keep_asset])
	if xmp_infos:
		immich.cleanupXmpBak(xmp_infos)

	# Verify kept photo retained merged metadata in PostgreSQL.
	ex = db.psql.fetchExInfo(keep_asset.id)
	assert ex is not None
	assert ex.rating == 5
	assert any(a.id == e2e_env["album_id"] for a in ex.albs)

	with db.psql.mkConn() as conn:
		with conn.cursor() as cur:
			cur.execute('SELECT "isFavorite", status, "deletedAt" FROM asset WHERE id = %s', (keep_asset.id,))
			keep_row = cur.fetchone()
			assert keep_row is not None
			assert keep_row[0] is True
			assert keep_row[1] == "active"
			assert keep_row[2] is None

			cur.execute('SELECT status, "deletedAt" FROM asset WHERE id = %s', (trash_asset.id,))
			trash_row = cur.fetchone()
			assert trash_row is not None
			assert trash_row[0] == "trashed"
			assert trash_row[1] is not None

	# Verify XMP sidecar written next to kept photo.
	xmp_path = rtm.pth.full(keep_asset.originalPath) + ".xmp"
	assert os.path.exists(xmp_path), f"Expected XMP sidecar at {xmp_path}"
	xmp_data = bsh.read(xmp_path)
	assert xmp_data is not None
	assert int(xmp_data.get("Rating", 0)) == 5


def test_immich_integrity_after_dedup(e2e_env):
	"""Query real Immich HTTP API after deduplication to confirm timelines, albums, and Trash load cleanly."""
	immich_url = e2e_env["immich_url"]
	headers_a = {"Authorization": f"Bearer {e2e_env['token_a']}"}
	headers_b = {"Authorization": f"Bearer {e2e_env['token_b']}"}

	# User A's kept asset loads cleanly with merged favorite & rating.
	keep_resp = requests.get(
		f"{immich_url}/api/assets/{e2e_env['assets']['base']}",
		headers=headers_a,
		timeout=10,
	)
	assert keep_resp.status_code == 200
	keep_json = keep_resp.json()
	assert keep_json["isFavorite"] is True
	assert keep_json["isTrashed"] is False
	assert keep_json["exifInfo"]["rating"] == 5

	# User A's timeline search succeeds and contains base + unrelated_a.
	tl_a = requests.post(f"{immich_url}/api/search/metadata", headers=headers_a, json={}, timeout=10)
	assert tl_a.status_code == 200
	tl_a_ids = {item["id"] for item in tl_a.json()["assets"]["items"]}
	assert e2e_env["assets"]["base"] in tl_a_ids
	assert e2e_env["assets"]["unrelated_a"] in tl_a_ids

	# User B's Trash contains exact_dup, while active timeline still has resized_dup and unrelated_b.
	trash_b = requests.post(
		f"{immich_url}/api/search/metadata",
		headers=headers_b,
		json={"trashedAfter": "2000-01-01T00:00:00Z"},
		timeout=10,
	)
	assert trash_b.status_code == 200
	trashed_b_ids = {item["id"] for item in trash_b.json()["assets"]["items"]}
	assert e2e_env["assets"]["exact_dup"] in trashed_b_ids

	tl_b = requests.post(f"{immich_url}/api/search/metadata", headers=headers_b, json={}, timeout=10)
	assert tl_b.status_code == 200
	tl_b_ids = {item["id"] for item in tl_b.json()["assets"]["items"]}
	assert e2e_env["assets"]["resized_dup"] in tl_b_ids
	assert e2e_env["assets"]["unrelated_b"] in tl_b_ids

	# Album endpoint loads cleanly for User B.
	album_resp = requests.get(
		f"{immich_url}/api/albums/{e2e_env['album_id']}",
		headers=headers_b,
		timeout=10,
	)
	assert album_resp.status_code == 200
	assert album_resp.json()["albumName"] == e2e_env["album_name"]
