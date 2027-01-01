import base64
import unittest

from runledger.ci_scaffold import ACTION_REF, ACTION_VERSION
from tools.check_action_pin import verify_pin


class ActionPinTests(unittest.TestCase):
    def responses(self, *, draft=False, tag_sha=None, source_version=ACTION_VERSION):
        sha = ACTION_REF.split("@")[1]
        def api(path):
            if "/releases/tags/" in path:
                return {"tag_name": "v" + ACTION_VERSION, "draft": draft, "prerelease": False,
                        "published_at": "2027-01-01T00:00:00Z"}
            if "/commits/" in path:
                return {"sha": tag_sha or sha}
            if "/contents/" in path:
                source = f'__version__ = "{source_version}"\n'.encode()
                return {"encoding": "base64", "content": base64.b64encode(source).decode()}
            self.fail(f"Unexpected API path {path}")
        return api

    def test_published_release_matches_pin_and_package(self):
        verify_pin(self.responses())

    def test_rejects_draft_moved_tag_and_wrong_version(self):
        for options in ({"draft": True}, {"tag_sha": "0" * 40}, {"source_version": "0.0.0"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                verify_pin(self.responses(**options))

    def test_rejects_unpinned_or_foreign_default(self):
        for ref in ("jjlmoya/runledger@main", "other/runledger@" + "a" * 40):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                verify_pin(self.responses(), action_ref=ref)


if __name__ == "__main__":
    unittest.main()
