import json
import re
import unittest
from importlib import resources

from xboxvirt.protocol import BUTTONS
from xboxvirt.server import WEB_FILES


def web(name):
    return resources.files("xboxvirt").joinpath("web", name).read_text()


class WebTest(unittest.TestCase):
    def test_button_order_matches_host(self):
        m = re.search(r"const BUTTONS = \[(.*?)\];", web("app.js"), re.S)
        names = re.findall(r'"([A-Z]+)"', m.group(1))
        self.assertEqual(tuple(names), BUTTONS)

    def test_every_page_button_is_known(self):
        html = web("index.html")
        used = set(re.findall(r'data-btn="([A-Z]+)"', html))
        self.assertEqual(used - set(BUTTONS), {"LT", "RT"})
        self.assertEqual(set(BUTTONS) - used, set())

    def test_no_inline_code_or_styles(self):
        # The page is served with a strict Content-Security-Policy.
        html = web("index.html")
        self.assertNotIn("style=", html)
        self.assertIsNone(re.search(r"<script>(?!\s*</script>)", html))
        self.assertIsNone(re.search(r"\son[a-z]+=", html))

    def test_files_exist_and_manifest_parses(self):
        for name in WEB_FILES:
            self.assertTrue(web(name))
        manifest = json.loads(web("manifest.webmanifest"))
        self.assertEqual(manifest["orientation"], "landscape")


if __name__ == "__main__":
    unittest.main()
