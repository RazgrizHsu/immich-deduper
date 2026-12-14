import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import chk
from torchvision.models import ResNet152_Weights  # noqa: F401 - ensure torchvision is imported before patching os.path.exists


class TestChkModel(unittest.TestCase):
	def test_model_found_locally(self):
		with patch('chk.os.path.exists', return_value=True), \
			patch('chk.envs') as mock_envs:
			mock_envs.ddupData = '/tmp/dedup_data'
			ok, msg = chk.model()

		self.assertTrue(ok)
		self.assertEqual(msg[0], 'Model weights found locally')
		self.assertIn('/tmp/dedup_data/models/checkpoints/', msg[1])

	def test_model_offline_missing(self):
		with patch('chk.os.path.exists', return_value=False), \
			patch('chk.envs') as mock_envs:
			mock_envs.ddupData = '/tmp/dedup_data'
			mock_envs.offline = True
			ok, msg = chk.model()

		self.assertFalse(ok)
		self.assertEqual(msg[0], 'Offline mode enabled but model weights not found')

	def test_model_download_success(self):
		fake_imgs = types.SimpleNamespace(getModel=MagicMock())
		with patch('chk.os.path.exists', return_value=False), \
			patch('chk.envs') as mock_envs, \
			patch.dict(sys.modules, {'imgs': fake_imgs}):
			mock_envs.ddupData = '/tmp/dedup_data'
			mock_envs.offline = False
			ok, msg = chk.model()

		self.assertTrue(ok)
		self.assertEqual(msg, ['Model weights downloaded successfully'])
		fake_imgs.getModel.assert_called_once_with()

	def test_model_download_failure_logs_error(self):
		fake_imgs = types.SimpleNamespace(getModel=MagicMock(side_effect=RuntimeError('network timeout')))
		with patch('chk.os.path.exists', return_value=False), \
			patch('chk.envs') as mock_envs, \
			patch('chk.lg.error') as mock_log_error, \
			patch.dict(sys.modules, {'imgs': fake_imgs}):
			mock_envs.ddupData = '/tmp/dedup_data'
			mock_envs.offline = False
			ok, msg = chk.model()

		self.assertFalse(ok)
		self.assertEqual(msg[0], 'Failed to download model weights')
		self.assertIn('network timeout', msg[1])
		mock_log_error.assert_called_once()


if __name__ == '__main__':
	unittest.main()
