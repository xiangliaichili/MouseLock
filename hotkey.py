"""组合键解析、格式化与 Windows 按键状态读取。

只依赖标准库，便于在没有安装 GUI 依赖时也能做单元测试。
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass

MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")

MODIFIER_VKS = {
    "ctrl": (0x11, 0xA2, 0xA3),  # VK_CONTROL / LCONTROL / RCONTROL
    "alt": (0x12, 0xA4, 0xA5),  # VK_MENU / LMENU / RMENU
    "shift": (0x10, 0xA0, 0xA1),  # VK_SHIFT / LSHIFT / RSHIFT
    "win": (0x5B, 0x5C),  # LWIN / RWIN
}

ALL_MODIFIER_VKS = {vk for vks in MODIFIER_VKS.values() for vk in vks}

SPECIAL_KEYS = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "insert": 0x2D,
    "delete": 0x2E,
}

VK_BY_NAME: dict[str, int] = dict(SPECIAL_KEYS)
NAME_BY_VK: dict[int, str] = {vk: name for name, vk in SPECIAL_KEYS.items()}

for _code in range(ord("A"), ord("Z") + 1):
    _name = chr(_code).lower()
    VK_BY_NAME[_name] = _code
    NAME_BY_VK[_code] = _name

for _code in range(ord("0"), ord("9") + 1):
    _name = chr(_code)
    VK_BY_NAME[_name] = _code
    NAME_BY_VK[_code] = _name

for _index in range(1, 13):
    _name = f"f{_index}"
    VK_BY_NAME[_name] = 0x6F + _index
    NAME_BY_VK[0x6F + _index] = _name

ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "option": "alt",
    "opt": "alt",
    "meta": "win",
    "super": "win",
    "cmd": "win",
    "escape": "esc",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "return": "enter",
}

DISPLAY_NAMES = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "backspace": "Backspace",
    "insert": "Insert",
    "delete": "Delete",
    "space": "Space",
    "enter": "Enter",
    "esc": "Esc",
    "home": "Home",
    "end": "End",
    "left": "←",
    "right": "→",
    "up": "↑",
    "down": "↓",
}


class HotkeyError(ValueError):
    """组合键不合法。"""


@dataclass(frozen=True)
class Hotkey:
    mods: frozenset[str]
    vk: int
    canonical: str

    def matches(self, vk: int, mods: frozenset[str] | set[str]) -> bool:
        return self.vk == vk and self.mods == frozenset(mods)

    @property
    def label(self) -> str:
        return format_hotkey(self.canonical)


def _normalise_token(token: str) -> str:
    token = token.strip().lower()
    if token in {"ctrl", "alt", "shift"}:
        return token
    if token in {"win", "windows"}:
        return "win"
    return ALIASES.get(token, token)


def parse_hotkey(text: str) -> Hotkey:
    """把 "ctrl+alt+l" 解析为 Hotkey，并对危险组合做限制。"""
    if not isinstance(text, str) or not text.strip():
        raise HotkeyError("组合键不能为空")

    raw = text.replace(" ", "").replace("＋", "+")
    parts = [p for p in raw.split("+") if p]
    if not parts:
        raise HotkeyError("组合键不能为空")

    mods: set[str] = set()
    keys: list[str] = []
    for part in parts:
        token = _normalise_token(part)
        if token in MODIFIER_ORDER:
            mods.add(token)
        elif token in VK_BY_NAME:
            keys.append(token)
        else:
            raise HotkeyError(f"无法识别的按键：{part}")

    if len(keys) != 1:
        raise HotkeyError("组合键必须包含且只包含一个主按键")
    if "win" in mods:
        raise HotkeyError("为保证锁定时仍能解锁，不支持 Win 键组合")

    key = keys[0]
    if not mods:
        raise HotkeyError("组合键至少需要包含 Ctrl 或 Alt")
    if not ({"ctrl", "alt"} & mods):
        raise HotkeyError("组合键至少需要包含 Ctrl 或 Alt（仅 Shift 容易和正常打字冲突）")

    if ("alt" in mods and key in {"f4", "tab", "esc", "space"}) or (
        "ctrl" in mods and key == "esc"
    ) or ("ctrl" in mods and "alt" in mods and key == "delete"):
        raise HotkeyError("该组合键是 Windows 系统快捷键，请换一个")

    canonical = "+".join([m for m in MODIFIER_ORDER if m in mods] + [key])
    return Hotkey(frozenset(mods), VK_BY_NAME[key], canonical)


def format_hotkey(canonical: str) -> str:
    labels = []
    for part in canonical.split("+"):
        if part in ("ctrl", "alt", "shift", "win"):
            labels.append(DISPLAY_NAMES[part])
        elif part.startswith("f") and part[1:].isdigit():
            labels.append(part.upper())
        else:
            labels.append(
                DISPLAY_NAMES.get(part, part.upper() if len(part) <= 2 else part)
            )
    return " + ".join(labels)


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
_user32.GetAsyncKeyState.restype = ctypes.c_short


def key_is_down(vk: int) -> bool:
    return bool(_user32.GetAsyncKeyState(int(vk)) & 0x8000)


def current_modifiers() -> set[str]:
    mods: set[str] = set()
    if any(key_is_down(vk) for vk in MODIFIER_VKS["ctrl"]):
        mods.add("ctrl")
    if any(key_is_down(vk) for vk in MODIFIER_VKS["alt"]):
        mods.add("alt")
    if any(key_is_down(vk) for vk in MODIFIER_VKS["shift"]):
        mods.add("shift")
    if any(key_is_down(vk) for vk in MODIFIER_VKS["win"]):
        mods.add("win")
    return mods


def combo_from_vk(vk: int) -> str | None:
    """由当前按下的修饰键 + 主键 vk 生成规范组合键，用于录制。"""
    if vk in ALL_MODIFIER_VKS:
        return None
    name = NAME_BY_VK.get(vk)
    if name is None:
        return None
    mods = current_modifiers()
    if not ({"ctrl", "alt"} & mods):
        return None
    return "+".join([m for m in MODIFIER_ORDER if m in mods] + [name])


def is_modifier_vk(vk: int) -> bool:
    return vk in ALL_MODIFIER_VKS
