from pathlib import Path
import re
import unittest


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


if __name__ == "__main__":
    unittest.main()
