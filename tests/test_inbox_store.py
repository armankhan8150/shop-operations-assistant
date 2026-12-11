import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inbox_store


class InboxStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.database = root / "inbox.sqlite3"
        self.legacy_file = root / "inbox.txt"
        self.database_patch = patch.object(inbox_store, "INBOX_DB", self.database)
        self.legacy_patch = patch.object(inbox_store, "LEGACY_INBOX", self.legacy_file)
        self.database_patch.start()
        self.legacy_patch.start()

    def tearDown(self):
        self.legacy_patch.stop()
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_imports_legacy_messages_once_and_keeps_completed_history(self):
        self.legacy_file.write_text(
            "Ayesha: 2 packets of chips\nBilal: 1 milk please\n",
            encoding="utf-8",
        )

        pending = inbox_store.list_pending_messages()
        self.assertEqual(len(pending), 2)
        self.assertEqual(pending[0]["customer"], "Ayesha")
        self.assertTrue(inbox_store.mark_completed(pending[0]["id"]))

        self.assertEqual([row["customer"] for row in inbox_store.list_pending_messages()], ["Bilal"])
        completed = inbox_store.list_completed_messages()
        self.assertEqual([row["customer"] for row in completed], ["Ayesha"])
        self.assertTrue(completed[0]["completed_at"])

    def test_new_customer_request_is_persisted_in_pending_queue(self):
        message_id = inbox_store.enqueue_message("Sana", "2 jars of spread, please")

        pending = inbox_store.list_pending_messages()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], message_id)
        self.assertEqual(pending[0]["message"], "2 jars of spread, please")

    def test_rejects_empty_customer_messages(self):
        with self.assertRaises(ValueError):
            inbox_store.enqueue_message("  ", "Order details")

    def test_cancel_removes_only_pending_message(self):
        message_id = inbox_store.enqueue_message("Hamza", "A drink, please")

        self.assertTrue(inbox_store.cancel_pending_message(message_id))
        self.assertEqual(inbox_store.list_pending_messages(), [])
        self.assertEqual(inbox_store.list_completed_messages(), [])


if __name__ == "__main__":
    unittest.main()
