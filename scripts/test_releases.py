from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import releases


def release(day, **fields):
    return {
        "tag_name": f"v{day}",
        "published_at": f"2026-01-{day:02}T12:00:00Z",
        "draft": False,
        "prerelease": False,
        "name": f"v{day}: New feature",
        **fields,
    }


class ReleaseTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "README.md"
        self.original = b"Bio\r\n<!-- releases:start -->\r\nOld\r\n<!-- releases:end -->\r\nFooter"
        self.path.write_bytes(self.original)

    def test_new_public_releases_replace_only_the_list(self):
        project = dict(full_name="bardisty/ficha", private=False, fork=False, archived=False)
        responses = {
            "users/bardisty/repos": [
                project,
                dict(project, full_name="bardisty/private", private=True),
                dict(project, full_name="bardisty/archive", archived=True),
                dict(project, full_name="bardisty/fork", fork=True),
                dict(project, full_name="bardisty/bardisty"),
            ],
            "repos/bardisty/ficha/releases": [
                release(1), release(6, draft=True), release(3), release(5, prerelease=True), release(2)
            ],
            "repos/ymmv-fyi/ymmv/releases": [release(4, name="YMMV v4", body="### Added\n- **Faster sync.**")],
        }
        with patch("releases.pages", side_effect=responses.__getitem__):
            releases.update(self.path)
            result = self.path.read_bytes()
            self.assertTrue(result.startswith(b"Bio\r\n<!-- releases:start -->\r\n"))
            self.assertTrue(result.endswith(b"\r\n<!-- releases:end -->\r\nFooter"))
            self.assertEqual(result.count(b"/releases/tag/"), 3)
            self.assertIn(b"Faster sync\r\n- [ficha v3]", result)
            self.assertLess(result.index(b"[YMMV v4]"), result.index(b"[ficha v3]"))
            self.assertLess(result.index(b"[ficha v3]"), result.index(b"[ficha v2]"))
            with patch.object(Path, "write_bytes") as write:
                releases.update(self.path)
                write.assert_not_called()

    def test_bad_markers_or_failed_fetch_leave_readme_intact(self):
        with patch("releases.pages", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                releases.update(self.path)
            self.assertEqual(self.path.read_bytes(), self.original)
            for bad in ("No markers", releases.END + releases.START, releases.START * 2 + releases.END):
                self.path.write_text(bad)
                with self.assertRaises(ValueError):
                    releases.update(self.path)
                self.assertEqual(self.path.read_text(), bad)

    def test_release_content_is_plain_text(self):
        item = release(1, tag_name="test/v1", name="test/v1: Fix [UI] <br>\n*layout*")
        self.assertEqual(
            releases.entry("bardisty/ficha", item),
            "- [ficha test/v1](https://github.com/bardisty/ficha/releases/tag/test%2Fv1)<br>\n"
            r"  Fix \[UI\] &lt;br&gt; \*layout\*",
        )
