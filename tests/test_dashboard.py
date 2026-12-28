import unittest
from unittest.mock import patch

import dashboard
from errors import ToolError


class ApiTest(unittest.TestCase):
    def test_passes_the_weather_on(self):
        with patch.object(dashboard, "get_weather", return_value={"city": "Oz"}):
            self.assertEqual(dashboard.Api().weather(), {"city": "Oz"})

    def test_reports_a_problem_instead_of_failing(self):
        with patch.object(dashboard, "get_weather", side_effect=ToolError("No signal.")):
            self.assertEqual(dashboard.Api().weather(), {"error": "No signal."})


if __name__ == "__main__":
    unittest.main()
