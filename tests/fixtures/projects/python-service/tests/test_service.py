import unittest

from weather.service import forecast


class ForecastTest(unittest.TestCase):
    def test_known_city(self):
        self.assertEqual(forecast("Moscow")["city"], "Moscow")

    def test_empty_city(self):
        with self.assertRaises(ValueError):
            forecast(" ")
