import unittest
from unittest.mock import patch

from assistant.window import dashboard
import jarvis


class OpenWindowTest(unittest.TestCase):
    def setUp(self):
        self.already_open = self.replace(jarvis.desktop, "already_open")
        self.already_open.return_value = False
        self.replace(jarvis.desktop, "keep_log")
        self.show_error = self.replace(jarvis.desktop, "show_error")
        self.run = self.replace(dashboard, "run")

    def replace(self, module, name):
        patcher = patch.object(module, name)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_opens_the_dashboard(self):
        jarvis.open_window()
        self.run.assert_called_once_with()
        self.show_error.assert_not_called()

    def test_opens_only_one(self):
        self.already_open.return_value = True
        jarvis.open_window()
        self.run.assert_not_called()

    def test_explains_a_failure_as_there_is_no_console(self):
        self.run.side_effect = RuntimeError
        with self.assertLogs(level="ERROR"), self.assertRaises(SystemExit):
            jarvis.open_window()
        self.show_error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
