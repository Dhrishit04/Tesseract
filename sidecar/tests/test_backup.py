"""Backup and restore of ~/.tesseract, including the vault's secrets."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import backup
import chat_store
from backup import BackupError, create_backup, restore_backup
from secret_store import get_secret, set_secret
from tests.secret_doubles import MemoryKeyring, PrivateHome


class BackupTests(PrivateHome, unittest.TestCase):
    def setUp(self):
        super().setUp()
        chat_store._store = None
        self.out = tempfile.TemporaryDirectory()
        self.file = str(Path(self.out.name, "tesseract-backup.tbak"))
        self.data = Path(self.home.name, ".tesseract")

    def tearDown(self):
        chat_store.get_chat_store().close()
        chat_store._store = None
        self.out.cleanup()
        super().tearDown()

    def members(self) -> list[str]:
        sealed = Path(self.file).read_bytes()[len(backup.MAGIC) + 1:]
        return zipfile.ZipFile(io.BytesIO(backup._open(sealed, "correct horse"))).namelist()

    def test_round_trip_to_a_new_computer(self):
        import keyring

        store = chat_store.get_chat_store()
        store.create_chat("m", "Trip plans")
        store.add_memory("Sister's birthday is 4 May")
        set_secret("openrouter_api_key", "sk-or-1")
        (self.data / "settings.json").write_text('{"user_name": "Sam"}', encoding="utf-8")
        (self.data / "models").mkdir()
        (self.data / "models" / "big.bin").write_bytes(b"x")
        create_backup(self.file, "correct horse")
        self.assertNotIn("files/models/big.bin", self.members())
        sealed = Path(self.file).read_bytes()
        for private in (b"sk-or-1", b"Trip plans", b"Sam", b"settings.json"):
            self.assertNotIn(private, sealed)  # the whole file is sealed, not only the keys

        # A new computer: empty folder, empty credential store.
        store.close()
        chat_store._store = None
        for file in sorted(self.data.rglob("*"), reverse=True):
            file.unlink() if file.is_file() else file.rmdir()
        keyring.set_keyring(MemoryKeyring())

        with self.assertRaises(BackupError):
            restore_backup(self.file, "wrong password")
        self.assertIsNone(get_secret("openrouter_api_key"))  # nothing touched before the password checks out
        restore_backup(self.file, "correct horse")
        self.assertEqual(get_secret("openrouter_api_key"), "sk-or-1")
        self.assertEqual(json.loads((self.data / "settings.json").read_text(encoding="utf-8")), {"user_name": "Sam"})
        restored = chat_store.get_chat_store()
        self.assertEqual([c["title"] for c in restored.list_chats()], ["Trip plans"])
        self.assertEqual([m["text"] for m in restored.list_memories()], ["Sister's birthday is 4 May"])

    def test_short_password_and_bad_files_are_refused(self):
        with self.assertRaises(BackupError):
            create_backup(self.file, "short")
        Path(self.file).write_text("not a zip", encoding="utf-8")
        with self.assertRaises(BackupError):
            restore_backup(self.file, "correct horse")

    def test_paths_outside_the_folder_are_refused(self):
        chat_store.get_chat_store()
        buffer = io.BytesIO()  # a crafted backup that knows the password
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("vault.json", "{}")
            archive.writestr("files/../../evil.txt", "x")
        Path(self.file).write_bytes(backup.MAGIC + bytes([backup.FORMAT]) + backup._seal(buffer.getvalue(), "correct horse"))
        with self.assertRaises(BackupError):
            restore_backup(self.file, "correct horse")
        self.assertFalse(Path(self.home.name, "evil.txt").exists())


class LogEndpointTests(PrivateHome, unittest.TestCase):
    def test_lists_and_reads_logs_by_name_only(self):
        from fastapi.testclient import TestClient

        import server

        logs = Path(self.home.name, ".tesseract", "logs")
        logs.mkdir(parents=True)
        (logs / "sidecar.log").write_bytes(b"started\n")
        Path(self.home.name, ".tesseract", "settings.json").write_text("{}", encoding="utf-8")
        client = TestClient(server.app, base_url="http://127.0.0.1")  # no lifespan: only the routes are needed
        self.assertEqual([log["name"] for log in client.get("/logs").json()["logs"]], ["sidecar.log"])
        self.assertEqual(client.get("/logs/sidecar.log").json()["text"], "started\n")
        self.assertEqual(client.get("/logs/settings.json").status_code, 404)
        self.assertEqual(client.get("/logs/..%2Fsettings.json").status_code, 404)


if __name__ == "__main__":
    unittest.main()
