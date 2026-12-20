import unittest

from backend import config
from backend.prompt import system_prompt


class PromptTest(unittest.TestCase):
    def test_names_the_loaded_model(self):
        text = system_prompt("Simpld Large")
        self.assertTrue(text.startswith("You are Simpld, an AI assistant running entirely on this person's own computer as Simpld Large."))
        self.assertIn("you are Simpld Large, an open-weights model", text)

    def test_reads_cleanly_without_a_model(self):
        text = system_prompt()
        self.assertIn("own computer. What", text)
        self.assertIn("you are Simpld, an open-weights model", text)
        self.assertNotIn("{", text)

    def test_every_catalogue_model_formats(self):
        for spec in config.MODELS.values():
            self.assertIn(spec["label"], system_prompt(spec["label"]))

    def test_stays_short(self):
        # Paid on every new chat, and small models follow short prompts better.
        self.assertLess(len(system_prompt("Simpld Small")), 3200)
