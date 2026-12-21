"""配置读写与密码哈希。

配置文件里只保存 PBKDF2 派生值和随机盐，不保存明文密码。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import asdict, dataclass
from pathlib import Path

from hotkey import HotkeyError, parse_hotkey

APP_TITLE = "鼠标锁"
DEFAULT_HOTKEY = "ctrl+alt+l"
UNLOCK_MODES = ("password", "face")
PBKDF2_ITERATIONS = 390_000
SCHEMA_VERSION = 1


class ConfigError(Exception):
    pass


def _clamp_int(value: object, minimum: int, maximum: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


@dataclass
class AppConfig:
    version: int = SCHEMA_VERSION
    hotkey: str = DEFAULT_HOTKEY
    unlock_mode: str = "password"
    salt: str = ""
    pwd_hash: str = ""
    iterations: int = PBKDF2_ITERATIONS
    face_threshold: int = 62
    face_hits: int = 3
    camera_index: int = -1
    countdown: int = 3
    block_switch_keys: bool = True
    setup_done: bool = False

    # ---- 密码 ----
    @property
    def has_password(self) -> bool:
        return bool(self.salt and self.pwd_hash)

    def set_password(self, password: str) -> None:
        if not isinstance(password, str):
            raise ValueError("密码格式不正确")
        if len(password) < 4:
            raise ValueError("密码至少需要 4 个字符")
        if len(password) > 128:
            raise ValueError("密码长度不能超过 128 个字符")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(self.iterations)
        )
        self.salt = base64.b64encode(salt).decode("ascii")
        self.pwd_hash = base64.b64encode(digest).decode("ascii")

    def verify_password(self, password: str) -> bool:
        if not self.has_password or not isinstance(password, str):
            return False
        try:
            salt = base64.b64decode(self.salt.encode("ascii"), validate=True)
            expected = base64.b64decode(self.pwd_hash.encode("ascii"), validate=True)
        except Exception:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(self.iterations)
        )
        return hmac.compare_digest(digest, expected)

    # ---- 校验 ----
    def normalise(self) -> None:
        try:
            self.hotkey = parse_hotkey(str(self.hotkey)).canonical
        except (HotkeyError, TypeError, ValueError):
            self.hotkey = DEFAULT_HOTKEY
        if self.unlock_mode not in UNLOCK_MODES:
            self.unlock_mode = "password"
        self.face_threshold = _clamp_int(self.face_threshold, 30, 95, 62)
        self.face_hits = _clamp_int(self.face_hits, 2, 8, 3)
        self.camera_index = _clamp_int(self.camera_index, -1, 8, -1)
        self.countdown = _clamp_int(self.countdown, 0, 5, 3)
        self.block_switch_keys = bool(self.block_switch_keys)
        self.iterations = _clamp_int(
            self.iterations, 100_000, 2_000_000, PBKDF2_ITERATIONS
        )
        self.setup_done = bool(self.setup_done)

    @classmethod
    def load(cls, path: Path) -> "AppConfig":
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ConfigError(f"配置文件损坏：{exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError("配置文件格式不正确")
        known = {f for f in cls.__dataclass_fields__}
        cfg = cls(**{k: v for k, v in raw.items() if k in known})
        cfg.normalise()
        return cfg

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(self), ensure_ascii=False, indent=2)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)
