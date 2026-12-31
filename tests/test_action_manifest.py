import unittest

from tools.sync_action import INSTALL, LEGACY, ROOT, legacy_content


class ActionManifestTests(unittest.TestCase):
    def test_legacy_manifest_matches_public_action(self):
        self.assertEqual(LEGACY.read_text(encoding="utf-8"), legacy_content())

    def test_root_action_installs_from_its_own_checkout(self):
        manifest = (ROOT / "action.yml").read_text(encoding="utf-8")
        self.assertIn(INSTALL, manifest)
        self.assertNotIn("$GITHUB_ACTION_PATH/../../..", manifest)
        self.assertIn("using: composite", manifest)


if __name__ == "__main__":
    unittest.main()
