"""Back up ~/.tesseract to one password-protected file, and restore it on this or another computer.

The whole file is one zip sealed with the user's password: chats and memories are as private as
the keys, and a sealed file can't be changed without the password. The vault's key lives in this
computer's credential store, so secrets.enc is useless elsewhere; the backup carries the secrets
as vault.json inside the sealed zip instead.
"""

import io
import json
import os
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from chat_store import get_chat_store
from secret_store import all_secrets, replace_secrets

MAGIC = b"TESSERACT-BACKUP"
FORMAT = 2  # 1 was an open zip with only the secrets sealed
MIN_PASSWORD = 8
# Large or rebuilt on demand: voice models download again, logs are this computer's.
SKIPPED = {"models", "logs", "secrets.enc", "tesseract.db", "tesseract.db-wal", "tesseract.db-shm"}


class BackupError(ValueError):
    pass


def _home() -> Path:
    return Path(os.path.expanduser("~")) / ".tesseract"


def _key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())


def _seal(data: bytes, password: str) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    return salt + nonce + AESGCM(_key(password, salt)).encrypt(nonce, data, None)


def _open(sealed: bytes, password: str) -> bytes:
    salt, nonce, body = sealed[:16], sealed[16:28], sealed[28:]
    try:
        return AESGCM(_key(password, salt)).decrypt(nonce, body, None)
    except (InvalidTag, ValueError):
        raise BackupError("Wrong password, or the backup is damaged.") from None


def create_backup(path: str, password: str) -> dict:
    if len(password) < MIN_PASSWORD:
        raise BackupError(f"Use a password of at least {MIN_PASSWORD} characters.")
    home = _home()
    target = Path(path).expanduser()
    if home in target.resolve().parents:
        raise BackupError("Save the backup outside the .tesseract folder.")
    store = get_chat_store()
    # shortcut: the zip is built in memory before sealing; fine for chats and settings, stream it if backups reach gigabytes.
    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory() as scratch:
        db_copy = Path(scratch, "tesseract.db")
        with store._lock, sqlite3.connect(db_copy) as copy:
            store._conn.backup(copy)  # a consistent snapshot even while chats are being written
        copy.close()
        files = 0
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("vault.json", json.dumps(all_secrets()))
            archive.write(db_copy, "files/tesseract.db")
            for file in sorted(home.rglob("*")):
                relative = file.relative_to(home)
                if file.is_file() and not file.is_symlink() and relative.parts[0] not in SKIPPED:
                    archive.write(file, f"files/{relative.as_posix()}")
                    files += 1
    target.write_bytes(MAGIC + bytes([FORMAT]) + _seal(buffer.getvalue(), password))
    return {"path": str(target), "files": files + 1}


def restore_backup(path: str, password: str) -> dict:
    """Checks the password before touching anything, then replaces the data with the backup's."""
    try:
        sealed = Path(path).expanduser().read_bytes()
    except OSError:
        raise BackupError("That file isn't a Tesseract backup.") from None
    if not sealed.startswith(MAGIC):
        raise BackupError("That file isn't a Tesseract backup.")
    if sealed[len(MAGIC):len(MAGIC) + 1] != bytes([FORMAT]):
        raise BackupError("This backup was made by a different version of Tesseract.")
    with zipfile.ZipFile(io.BytesIO(_open(sealed[len(MAGIC) + 1:], password))) as archive:
        names = archive.namelist()
        secrets = json.loads(archive.read("vault.json"))
        home = _home().resolve()
        members = []
        for name in names:
            if not name.startswith("files/") or name.endswith("/"):
                continue
            target = (home / name[len("files/"):]).resolve()
            if home not in target.parents:  # a crafted archive must not write outside the folder
                raise BackupError("The backup contains an unsafe path.")
            members.append((name, target))
        replace_secrets(secrets)
        files = 0
        for name, target in members:
            if target.name == "tesseract.db":
                with tempfile.TemporaryDirectory() as scratch:
                    archive.extract(name, scratch)
                    store = get_chat_store()
                    with sqlite3.connect(Path(scratch, name)) as source, store._lock:
                        source.backup(store._conn)  # into the live database, so open chats see it at once
                    source.close()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
            files += 1
    return {"files": files}
