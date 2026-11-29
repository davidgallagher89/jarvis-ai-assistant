import unittest

from local_server import add_project_guide, needs_project_guide


class ProjectGuideTests(unittest.TestCase):
    def test_detects_questions_about_jarvis_operations(self):
        self.assertTrue(needs_project_guide("Come faccio un backup di Jarvis?"))
        self.assertTrue(needs_project_guide("Dove si trova il database locale?"))
        self.assertFalse(needs_project_guide("Raccontami una storia sui draghi."))

    def test_adds_the_current_readme_only_for_project_questions(self):
        base_instruction = "Sei J.A.R.V.I.S."
        self_help = add_project_guide(
            base_instruction, "Come faccio un backup di Jarvis?"
        )
        unrelated = add_project_guide(base_instruction, "Ciao, come stai?")
        self.assertIn("--- GUIDA LOCALE J.A.R.V.I.S. ---", self_help)
        self.assertIn("AES-256-GCM", self_help)
        self.assertIn("Jarvis Backups", self_help)
        self.assertEqual(unrelated, base_instruction)


if __name__ == "__main__":
    unittest.main()
