"""Images models see: 720p scaling, read_file on pictures, and tool results that carry them."""

import asyncio
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from backend import images, local_tools, tool_chat
from backend.toolbox import Toolbox


def picture(size, mode="RGB", fmt="PNG"):
    buffer = io.BytesIO()
    Image.new(mode, size, "red").save(buffer, fmt)
    return buffer.getvalue()


def opened(url):
    header, _, payload = url.partition(",")
    return header, Image.open(io.BytesIO(base64.b64decode(payload)))


class ImagesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_fit_keeps_720p_in_either_orientation_and_never_upscales(self):
        self.assertEqual(images.fit(3840, 2160), (1280, 720))
        self.assertEqual(images.fit(1080, 1920), (720, 1280))
        self.assertEqual(images.fit(2000, 600), (1280, 384))  # wide: the long side binds
        self.assertEqual(images.fit(800, 600), (800, 600))
        self.assertEqual(images.fit(1280, 720), (1280, 720))

    def test_large_pictures_are_scaled_down_and_flattened(self):
        encoded = images.encode(picture((2560, 1440), "RGBA"))
        header, image = opened(encoded["url"])
        self.assertEqual(header, "data:image/jpeg;base64")
        self.assertEqual(image.size, (1280, 720))
        self.assertEqual((encoded["original_width"], encoded["original_height"]), (2560, 1440))
        with self.assertRaises(ValueError):
            images.encode(b"not a picture")

    def test_read_file_returns_an_image_for_the_model(self):
        (self.root / "shot.png").write_bytes(picture((1920, 1080)))
        result = local_tools.execute_file("read_file", {"path": "shot.png"}, str(self.root))
        self.assertEqual((result["type"], result["width"], result["height"]), ("image", 1920, 1080))
        self.assertIn("1280x720", result["note"])
        self.assertEqual(opened(result["images"][0])[1].size, (1280, 720))
        # Small images keep their size; text files read as before.
        (self.root / "icon.gif").write_bytes(picture((64, 32), fmt="GIF"))
        small = local_tools.execute_file("read_file", {"path": "icon.gif"}, str(self.root))
        self.assertNotIn("note", small)
        self.assertEqual(opened(small["images"][0])[1].size, (64, 32))
        (self.root / "notes.txt").write_bytes(b"hello\n")
        self.assertEqual(local_tools.execute_file("read_file", {"path": "notes.txt"}, str(self.root))["content"], "hello\n")
        (self.root / "fake.png").write_text("not an image")
        with self.assertRaisesRegex(ValueError, "not an image"):
            local_tools.execute_file("read_file", {"path": "fake.png"}, str(self.root))

    def test_tool_images_leave_the_text_and_are_sized(self):
        big = "data:image/png;base64," + base64.b64encode(picture((2000, 2000))).decode()
        small = "data:image/png;base64," + base64.b64encode(picture((100, 50))).decode()
        call = {"id": "c1", "function": {"name": "browser_take_screenshot"}}
        message = tool_chat.tool_message(call, {"url": "https://example.com", "images": [big, small, "data:text/html,x"]})
        self.assertEqual(json.loads(message["content"]),
                         {"url": "https://example.com", "image_count": 2, "images_dropped": 1})
        self.assertEqual(opened(message["images"][0])[1].size, (720, 720))
        self.assertEqual(message["images"][1], small)  # already small: sent unchanged
        plain = tool_chat.tool_message(call, {"ok": True})
        self.assertNotIn("images", plain)
        # The activity list counts images instead of storing them again.
        self.assertEqual(tool_chat._for_display({"images": [big], "a": 1}), {"a": 1, "image_count": 1})

    def test_only_providers_that_send_images_may(self):
        url = "data:image/png;base64," + base64.b64encode(picture((10, 10))).decode()

        class Provider:
            sends_images = False

            def tools(self):
                return [{"type": "function", "function": {"name": "snap", "parameters": {}}}]

            def instructions(self):
                return ""

            async def execute(self, name, arguments, project):
                return {"images": [url], "text": "x" * 10}

        provider = Provider()
        self.assertNotIn("images", asyncio.run(Toolbox([provider]).execute("snap", {}, ".")))
        provider.sends_images = True
        self.assertEqual(asyncio.run(Toolbox([provider]).execute("snap", {}, "."))["images"], [url])


if __name__ == "__main__":
    unittest.main()
