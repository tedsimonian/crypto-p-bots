from __future__ import annotations

import base64
import hashlib
import json
import tempfile
from pathlib import Path

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import ApiCreds
from py_clob_client.exceptions import PolyApiException

from crypto_bots.core.config import Settings
from crypto_bots.core.constants import CLOB_HOST
from crypto_bots.core.console import BotConsole
from crypto_bots.core.exceptions import AuthError, ConfigError


class PolymarketAuth:
    settings: Settings
    private_key: str
    funder_address: str
    signature_type: int
    chain_id: int
    host: str
    console: BotConsole
    cache_path: Path

    def __init__(self, settings: Settings):
        self.settings = settings
        self.private_key = settings.private_key
        self.funder_address = settings.funder_address
        self.signature_type = settings.signature_type
        self.chain_id = settings.chain_id or 137
        self.host = settings.clob_host or CLOB_HOST
        self.console = BotConsole()
        self.cache_path = Path.home() / ".crypto-bots" / "credentials.json"

    def get_client(self) -> ClobClient | None:
        if self.settings.paper_mode:
            return None

        if not self.private_key:
            raise ConfigError(
                "Missing PRIVATE_KEY. Add it to your environment before running live mode."
            )
        if not self.funder_address:
            raise ConfigError(
                "Missing FUNDER_ADDRESS. Add your funded wallet/proxy address for live mode."
            )

        self.console.info("Connecting to your Polymarket account...")

        creds = self._load_credentials()
        if creds is None:
            creds = self._derive_credentials()
            self._save_credentials(creds)

        client = ClobClient(
            self.host,
            key=self.private_key,
            chain_id=self.chain_id,
            creds=creds,
            signature_type=self.signature_type,
            funder=self.funder_address,
        )

        try:
            client.get_api_keys()
        except PolyApiException as exc:
            if exc.status_code != 401:
                raise AuthError(
                    "Failed to validate API credentials with Polymarket."
                ) from exc

            creds = self._derive_credentials()
            self._save_credentials(creds)
            client = ClobClient(
                self.host,
                key=self.private_key,
                chain_id=self.chain_id,
                creds=creds,
                signature_type=self.signature_type,
                funder=self.funder_address,
            )

        self.console.info("Connected! Your wallet is ready.")
        return client

    def _derive_credentials(self) -> ApiCreds:
        temp_client = ClobClient(
            self.host, key=self.private_key, chain_id=self.chain_id
        )
        return temp_client.create_or_derive_api_creds()

    def _save_credentials(self, creds: ApiCreds) -> None:
        payload = {
            "api_key": creds.api_key,
            "api_secret": creds.api_secret,
            "api_passphrase": creds.api_passphrase,
        }

        key_hash = hashlib.sha256(self.private_key.encode("utf-8")).hexdigest()
        key_bytes = hashlib.sha256(self.private_key.encode("utf-8")).digest()
        plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        encrypted = bytes(
            value ^ key_bytes[index % len(key_bytes)]
            for index, value in enumerate(plaintext)
        )

        self.cache_path.parent.mkdir(parents=True, exist_ok=True)

        cache: dict[str, object] = {"version": 1, "entries": {}}
        if self.cache_path.exists():
            try:
                existing = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    cache = existing
            except (OSError, json.JSONDecodeError):
                cache = {"version": 1, "entries": {}}

        existing_entries = cache.get("entries")
        if isinstance(existing_entries, dict):
            entries: dict[str, str] = {
                str(key): str(value) for key, value in existing_entries.items()
            }
        else:
            entries = {}

        entries[key_hash] = base64.b64encode(encrypted).decode("utf-8")
        cache["entries"] = entries
        tmp_fd, tmp_path = tempfile.mkstemp(dir=self.cache_path.parent, suffix=".tmp")
        try:
            with open(tmp_fd, "w", encoding="utf-8") as f:
                json.dump(cache, f, indent=2)
            Path(tmp_path).replace(self.cache_path)
        except BaseException:
            Path(tmp_path).unlink(missing_ok=True)
            raise

    def _load_credentials(self) -> ApiCreds | None:
        if not self.cache_path.exists() or not self.private_key:
            return None

        try:
            cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if not isinstance(cache, dict):
                return None

            entries = cache.get("entries")
            if not isinstance(entries, dict):
                return None

            key_hash = hashlib.sha256(self.private_key.encode("utf-8")).hexdigest()
            encrypted_b64 = entries.get(key_hash)
            if not isinstance(encrypted_b64, str):
                return None

            encrypted = base64.b64decode(encrypted_b64)
            key_bytes = hashlib.sha256(self.private_key.encode("utf-8")).digest()
            decrypted = bytes(
                value ^ key_bytes[index % len(key_bytes)]
                for index, value in enumerate(encrypted)
            )
            payload = json.loads(decrypted.decode("utf-8"))
            if not isinstance(payload, dict):
                return None

            api_key = payload.get("api_key")
            api_secret = payload.get("api_secret")
            api_passphrase = payload.get("api_passphrase")
            if not isinstance(api_key, str):
                return None
            if not isinstance(api_secret, str):
                return None
            if not isinstance(api_passphrase, str):
                return None

            return ApiCreds(
                api_key=api_key,
                api_secret=api_secret,
                api_passphrase=api_passphrase,
            )
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            return None
