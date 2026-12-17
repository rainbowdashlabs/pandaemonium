import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, HTTPException

from web.static import mount_frontend, static_response


class StaticResponseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        (cls.root / "assets").mkdir()
        (cls.root / "index.html").write_text("shell")
        (cls.root / "build.json").write_text("{}")
        (cls.root / "favicon.svg").write_text("<svg/>")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def assert_shell(self, path: str):
        response = static_response(self.root, path)
        self.assertTrue(str(response.path).endswith("/index.html"), path)
        self.assertEqual("noindex, nofollow", response.headers["x-robots-tag"], path)

    def test_app_routes_get_the_noindex_shell(self):
        for path in ("", "/", "decks/3", "index.html", "./index.html", "decks/../index.html", "decks/..", "./",
                     "a\x00b"):
            self.assert_shell(path)

    def test_built_files_are_served(self):
        response = static_response(self.root, "favicon.svg")
        self.assertTrue(str(response.path).endswith("favicon.svg"))
        self.assertNotIn("x-robots-tag", response.headers)

    def test_build_info_is_not_cached(self):
        self.assertEqual("no-store", static_response(self.root, "build.json").headers["cache-control"])

    def test_paths_outside_the_build_fall_back_to_the_shell(self):
        self.assert_shell("../main.py")
        self.assert_shell("/etc/passwd")

    def test_unknown_api_paths_are_404_not_the_shell(self):
        app = FastAPI()
        mount_frontend(app, self.root)
        spa = next(route.endpoint for route in app.routes if getattr(route, "path", "") == "/{path:path}")
        for path in ("api", "api/", "api/decks/x"):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(spa(path))
            self.assertEqual(404, raised.exception.status_code)
        self.assertTrue(str(asyncio.run(spa("apis")).path).endswith("index.html"))


if __name__ == "__main__":
    unittest.main()
