from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class GatewayComposeTests(unittest.TestCase):
    def test_nginx_conf_directory_is_mounted_instead_of_single_file(self):
        compose = (ROOT / "deploy" / "compose.gateway.yml").read_text(encoding="utf-8")

        self.assertIn("../nginx/conf.d:/etc/nginx/conf.d:ro", compose)
        self.assertNotIn(
            "../nginx/conf.d/default.conf:/etc/nginx/conf.d/default.conf:ro",
            compose,
        )

    def test_release_managed_nginx_config_is_inside_mounted_directory(self):
        compose = (ROOT / "deploy" / "compose.gateway.yml").read_text(encoding="utf-8")
        config = ROOT / "nginx" / "conf.d" / "default.conf"

        self.assertTrue(config.is_file())
        self.assertIn("../nginx/conf.d:/etc/nginx/conf.d:ro", compose)


if __name__ == "__main__":
    unittest.main()
