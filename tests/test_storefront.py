import unittest
from unittest.mock import patch

import storefront


class StorefrontTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {
            "Lays Masala": {"price": 60, "available": 3},
            "Pepsi 1.5L": {"price": 220, "available": 2},
        }

    @patch("storefront.enqueue_message")
    def test_cart_request_is_sent_to_the_pending_inbox(self, enqueue):
        error = storefront.submit_cart(
            "Ayesha",
            "Please call before delivery",
            {"Lays Masala": 2, "Pepsi 1.5L": 1},
            self.catalog,
        )

        self.assertIsNone(error)
        enqueue.assert_called_once()
        customer, message = enqueue.call_args.args
        self.assertEqual(customer, "Ayesha")
        self.assertIn("2 x Lays Masala", message)
        self.assertIn("1 x Pepsi 1.5L", message)
        self.assertIn("Estimated total: PKR 340", message)
        self.assertIn("Please call before delivery", message)

    @patch("storefront.enqueue_message")
    def test_cart_is_rejected_if_stock_changed_before_checkout(self, enqueue):
        error = storefront.submit_cart(
            "Ayesha",
            "",
            {"Lays Masala": 4},
            self.catalog,
        )

        self.assertIn("Only 3", error)
        enqueue.assert_not_called()


if __name__ == "__main__":
    unittest.main()
