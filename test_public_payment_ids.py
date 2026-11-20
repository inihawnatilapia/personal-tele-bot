import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import database


class PublicPaymentIdTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_database_path = database.DATABASE_PATH
        self.temp_directory = tempfile.TemporaryDirectory()
        database.DATABASE_PATH = Path(self.temp_directory.name) / "payments.sqlite3"
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_database_path
        self.temp_directory.cleanup()

    def test_public_ids_are_four_digits_and_internal_primary_key_is_unchanged(self):
        first_public_id = database.create_payment_submission(
            10001,
            "receipt-1",
            "",
        )
        second_public_id = database.create_payment_submission(
            10002,
            "receipt-2",
            "",
        )

        self.assertIsNotNone(first_public_id)
        self.assertIsNotNone(second_public_id)
        self.assertTrue(1000 <= first_public_id <= 9999)
        self.assertTrue(1000 <= second_public_id <= 9999)
        self.assertNotEqual(first_public_id, second_public_id)
        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection:
            rows = connection.execute(
                """
                SELECT payment_id, public_payment_id
                FROM payments
                ORDER BY payment_id
                """
            ).fetchall()
        self.assertEqual([row[0] for row in rows], [1, 2])
        self.assertEqual(
            [row[1] for row in rows],
            [first_public_id, second_public_id],
        )

    def test_allocator_retries_when_a_random_id_is_already_reserved(self):
        with patch.object(
            database.secrets,
            "randbelow",
            side_effect=[42, 42, 43],
        ) as randbelow:
            first_public_id = database.create_payment_submission(
                10001,
                "receipt-1",
                "",
            )
            second_public_id = database.create_payment_submission(
                10002,
                "receipt-2",
                "",
            )

        self.assertEqual(first_public_id, 1042)
        self.assertEqual(second_public_id, 1043)
        self.assertEqual(randbelow.call_count, 3)

    def test_deleted_payment_id_remains_reserved_and_is_never_reused(self):
        with patch.object(
            database.secrets,
            "randbelow",
            side_effect=[0, 0, 1],
        ):
            deleted_public_id = database.create_payment_submission(
                10001,
                "receipt-1",
                "",
            )
            self.assertEqual(deleted_public_id, 1000)
            self.assertTrue(database.delete_pending_payment(deleted_public_id))
            next_public_id = database.create_payment_submission(
                10002,
                "receipt-2",
                "",
            )

        self.assertEqual(next_public_id, 1001)
        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection:
            reservation = connection.execute(
                "SELECT public_payment_id FROM reserved_payment_ids "
                "WHERE public_payment_id = ?",
                (deleted_public_id,),
            ).fetchone()
        self.assertEqual(reservation, (deleted_public_id,))
        self.assertIsNone(database.get_payment_submission(deleted_public_id))

    def test_exhaustion_raises_without_creating_or_reusing_an_id(self):
        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection, connection:
            connection.executemany(
                "INSERT INTO reserved_payment_ids (public_payment_id) VALUES (?)",
                ((payment_id,) for payment_id in range(1000, 10000)),
            )

        with patch.object(database.secrets, "randbelow") as randbelow:
            with self.assertRaises(database.PaymentPublicIdExhausted):
                database.create_payment_submission(10001, "receipt", "")
        randbelow.assert_not_called()
        self.assertEqual(database.get_pending_payments(), [])

    def test_legacy_payment_migration_preserves_internal_primary_key(self):
        legacy_path = Path(self.temp_directory.name) / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy_path)) as connection, connection:
            connection.execute(
                """
                CREATE TABLE payments (
                    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_user_id INTEGER NOT NULL,
                    receipt_file_id TEXT NOT NULL,
                    vault_code TEXT NOT NULL,
                    payment_status TEXT NOT NULL DEFAULT 'PENDING',
                    submission_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    admin_verification_status TEXT NOT NULL DEFAULT 'PENDING',
                    admin_notification_status TEXT NOT NULL DEFAULT 'PENDING'
                )
                """
            )
            connection.execute(
                """
                INSERT INTO payments (
                    payment_id, telegram_user_id, receipt_file_id, vault_code
                ) VALUES (77, 10001, 'legacy-receipt', 'legacy-vault')
                """
            )
        database.DATABASE_PATH = legacy_path

        database.initialize_database()

        with closing(sqlite3.connect(legacy_path)) as connection:
            row = connection.execute(
                """
                SELECT payment_id, public_payment_id
                FROM payments
                WHERE payment_id = 77
                """
            ).fetchone()
        self.assertEqual(row[0], 77)
        self.assertTrue(1000 <= row[1] <= 9999)
        self.assertEqual(
            database.get_payment_submission(row[1])["receipt_file_id"],
            "legacy-receipt",
        )

    def test_duplicate_submission_token_does_not_reserve_an_extra_id(self):
        first_public_id = database.create_payment_submission(
            10001,
            "receipt-1",
            "",
            submission_token="same-submission",
        )
        duplicate_public_id = database.create_payment_submission(
            10001,
            "receipt-2",
            "",
            submission_token="same-submission",
        )

        self.assertIsNotNone(first_public_id)
        self.assertIsNone(duplicate_public_id)
        with closing(sqlite3.connect(database.DATABASE_PATH)) as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM payments"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM reserved_payment_ids"
                ).fetchone()[0],
                1,
            )


if __name__ == "__main__":
    unittest.main()
