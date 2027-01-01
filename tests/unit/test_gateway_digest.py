from pathlib import Path
import re
import unittest
from unittest.mock import Mock, patch

from scripts.release_gateway import Gateway


ROOT = Path(__file__).resolve().parents[2]


class GatewayImagePinTests(unittest.TestCase):
    def test_shared_gateway_uses_versioned_official_image_and_full_digest(self):
        compose = (ROOT / "deploy/compose.gateway.yml").read_text(encoding="utf-8")
        match = re.search(r"^\s+image:\s*(\S+)\s*$", compose, re.MULTILINE)
        self.assertIsNotNone(match)
        self.assertRegex(
            match.group(1),
            r"^nginx:stable-alpine3\.24@sha256:[a-f0-9]{64}$",
        )



    def test_gateway_reload_does_not_compare_nginx_dump_to_single_file_digest(self):
        gateway = object.__new__(Gateway)
        gateway.nginx = Mock(return_value='nginx dump with expanded includes')
        gateway.workers = Mock(side_effect=[{'old-worker'}, {'new-worker'}])
        gateway.ready = Mock()
        gateway.ready.exists.return_value = False

        with patch('scripts.release_gateway.time.monotonic', side_effect=[0.0, 0.1]):
            with patch('scripts.release_gateway.time.sleep'):
                gateway.reload(())

        gateway.nginx.assert_any_call('nginx', '-t')
        gateway.nginx.assert_any_call('nginx', '-s', 'reload')

if __name__ == "__main__":
    unittest.main()
