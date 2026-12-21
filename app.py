"""鼠标锁 —— 全局锁定鼠标的本地专注工具。"""

from __future__ import annotations

import argparse
import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import ui
from config import AppConfig, ConfigError
from face import FaceError, FaceService, dependencies_available, preview_to_photoimage
from hooks import HookError, InputHooks
from hotkey import HotkeyError, parse_hotkey
from overlay import CountdownOverlay, LockOverlay, PasswordDialog
from winutil import (
    SingleInstance,
    enable_dpi_awareness,
    move_cursor_to_center,
    set_app_user_model_id,
)

APP_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = APP_DIR / "data"


class MouseLockApp:
    def __init__(self, root: tk.Tk, data_dir: Path) -> None:
        self.root = root
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"

        self.root.title("鼠标锁")
        self.root.configure(bg=ui.BG)
        width = 780
        height = min(700, max(620, self.root.winfo_screenheight() - 80))
        x = max(20, (self.root.winfo_screenwidth() - width) // 2)
        y = max(20, (self.root.winfo_screenheight() - height) // 2 - 20)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(700, 600)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        icon = APP_DIR / "assets" / "icon.ico"
        if icon.exists():
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass
        self.root.after(250, self._bring_to_front)

        ui.apply_theme(self.root)

        self.cfg = self._load_config()
        self.hooks: InputHooks | None = None
        self.events: queue.Queue = queue.Queue()
        self.locked_event = threading.Event()
        self.locked = False
        self.overlay: LockOverlay | None = None
        self.pwd_dialog: PasswordDialog | None = None
        self.setup_dialog: SetupDialog | None = None
        self.enroll_dialog: EnrollDialog | None = None
        self.password_dialog: ChangePasswordDialog | None = None

        self.face_ok, self.face_reason = dependencies_available()
        self.face_service = FaceService(
            self.data_dir,
            threshold=self.cfg.face_threshold,
            hits=self.cfg.face_hits,
            camera_index=self.cfg.camera_index,
        )
        self.face_thread: threading.Thread | None = None
        self.face_stop: threading.Event | None = None
        self.face_frames: queue.Queue | None = None
        self.face_events: queue.Queue | None = None
        self._face_success = False

        self._recording = False
        self._record_after: str | None = None
        self._poll_after: str | None = None
        self._toast_after: str | None = None
        self._quitting = False
        self._pw_fails = 0
        self._pw_block_until = 0.0
        self._countdown: CountdownOverlay | None = None

        self._build_ui()
        self._refresh()
        self._start_hooks()
        self._poll()
        self.root.after(180, self._maybe_first_run)

    # ------------------------------------------------------------------ 配置
    def _bring_to_front(self) -> None:
        try:
            if self.setup_dialog:
                self.setup_dialog.top.lift()
                self.setup_dialog.password.focus_set()
                return
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    def _load_config(self) -> AppConfig:
        try:
            return AppConfig.load(self.config_path)
        except ConfigError as exc:
            backup = self.config_path.with_name(
                f"config.broken-{int(time.time())}.json"
            )
            try:
                self.config_path.replace(backup)
            except Exception:
                pass
            messagebox.showwarning(
                "配置读取失败",
                f"{exc}\n\n原配置已备份，程序将使用默认设置。\n"
                "如果之前设置过密码，需要重新设置。",
            )
            return AppConfig()

    def _save_config(self, toast: str | None = None, silent: bool = False) -> bool:
        try:
            self.cfg.normalise()
            self.cfg.save(self.config_path)
            if self.hooks:
                self.hooks.update_hotkey(parse_hotkey(self.cfg.hotkey))
                self.hooks.block_switch_keys = self.cfg.block_switch_keys
        except Exception as exc:
            if not silent:
                messagebox.showerror("保存失败", f"无法保存配置：{exc}")
            return False
        self._refresh()
        if toast:
            self._toast(toast)
        return True

    # ------------------------------------------------------------------ 界面
    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=ui.BG)
        header.pack(fill="x", padx=28, pady=(22, 4))
        left = tk.Frame(header, bg=ui.BG)
        left.pack(side="left")
        tk.Label(
            left,
            text="鼠标锁",
            font=(ui.FONT_FAMILY, 22, "bold"),
            fg=ui.TEXT,
            bg=ui.BG,
        ).pack(anchor="w")
        tk.Label(
            left,
            text="全局锁定鼠标 · 专注模式 · 完全本地运行",
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.BG,
        ).pack(anchor="w", pady=(3, 0))

        self.header_status = tk.Label(
            header,
            text="● 未锁定",
            font=ui.font(10, "bold"),
            fg=ui.GREEN,
            bg=ui.GREEN_SOFT,
            padx=14,
            pady=7,
        )
        self.header_status.pack(side="right", pady=6)

        self.notebook = ttk.Notebook(self.root, height=490)
        self.notebook.pack(fill="both", expand=True, padx=18, pady=(8, 0))

        self.home_tab = tk.Frame(self.notebook, bg=ui.BG)
        self.notebook.add(self.home_tab, text="主页")

        settings_host = ui.ScrollableFrame(self.notebook)
        self.notebook.add(settings_host, text="设置")
        self.settings_scroll = settings_host
        settings = settings_host.inner

        help_tab = tk.Frame(self.notebook, bg=ui.BG)
        self.notebook.add(help_tab, text="帮助")

        self._build_home(self.home_tab)
        self._build_settings(settings)
        self._build_help(help_tab)

        self.footer = tk.Label(
            self.root,
            text="配置文件与人脸模型仅保存在本机 data 目录",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.BG,
        )
        self.footer.pack(fill="x", padx=30, pady=(4, 10))

    def _build_home(self, parent: tk.Frame) -> None:
        status = ui.card(parent)
        status.pack(fill="x", padx=8, pady=(10, 0))
        inner = tk.Frame(status, bg=ui.CARD)
        inner.pack(fill="x", padx=24, pady=20)

        top = tk.Frame(inner, bg=ui.CARD)
        top.pack(fill="x")
        self.state_dot = tk.Canvas(
            top, width=16, height=16, bg=ui.CARD, highlightthickness=0
        )
        self.state_dot.pack(side="left", pady=3)
        self._dot = self.state_dot.create_oval(
            3, 3, 13, 13, fill=ui.GREEN, outline=""
        )
        self.state_title = tk.Label(
            top,
            text="未锁定",
            font=ui.font(14, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        )
        self.state_title.pack(side="left", padx=(8, 0))
        self.state_sub = tk.Label(
            top,
            text="点击下方按钮，开始一段不被打断的时间",
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.CARD,
        )
        self.state_sub.pack(side="left", padx=(12, 0), pady=(4, 0))

        ui.hline(inner).pack(fill="x", pady=(16, 14))
        chips = tk.Frame(inner, bg=ui.CARD)
        chips.pack(fill="x")
        tk.Label(
            chips, text="解锁方式", font=ui.font(8), fg=ui.FAINT, bg=ui.CARD
        ).pack(side="left")
        self.mode_chip = ui.chip(chips, "密码")
        self.mode_chip.pack(side="left", padx=(8, 18))
        tk.Label(
            chips, text="组合键", font=ui.font(8), fg=ui.FAINT, bg=ui.CARD
        ).pack(side="left")
        self.hotkey_home_chip = ui.chip(chips, "Ctrl + Alt + L")
        self.hotkey_home_chip.pack(side="left", padx=(8, 18))
        tk.Label(
            chips, text="人脸", font=ui.font(8), fg=ui.FAINT, bg=ui.CARD
        ).pack(side="left")
        self.face_home_chip = ui.chip(chips, "未录入", fg=ui.MUTED, bg="#F1F5F9")
        self.face_home_chip.pack(side="left", padx=(8, 0))

        self.lock_button = tk.Button(
            parent,
            text="开始锁定鼠标",
            font=(ui.FONT_FAMILY, 15, "bold"),
            bg=ui.ACCENT,
            fg="#FFFFFF",
            activebackground=ui.ACCENT_DARK,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            cursor="hand2",
            pady=15,
            command=self._begin_lock,
        )
        self.lock_button.pack(fill="x", padx=8, pady=(16, 0))
        self.lock_button.bind(
            "<Enter>", lambda _e: self.lock_button.configure(bg=ui.ACCENT_DARK)
        )
        self.lock_button.bind(
            "<Leave>", lambda _e: self.lock_button.configure(bg=ui.ACCENT)
        )

        info = ui.card(parent)
        info.pack(fill="x", padx=8, pady=(14, 0))
        info_inner = tk.Frame(info, bg=ui.CARD)
        info_inner.pack(fill="x", padx=22, pady=16)
        tk.Label(
            info_inner,
            text="锁定后",
            font=ui.font(9, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(anchor="w")
        for text in (
            "鼠标移动、点击、滚轮全部失效，键盘仍然可用；",
            "按组合键呼出密码框，密码正确后恢复鼠标；",
            "Win、Alt+Tab、Alt+F4 等切换键会被暂时屏蔽。",
        ):
            tk.Label(
                info_inner,
                text="· " + text,
                font=ui.font(9),
                fg=ui.MUTED,
                bg=ui.CARD,
            ).pack(anchor="w", pady=(4, 0))

        tip = tk.Frame(parent, bg=ui.AMBER_SOFT)
        tip.pack(fill="x", padx=8, pady=(12, 0))
        tk.Label(
            tip,
            text="这是自律工具，不是安全软件：任务管理器仍可结束本程序。请先阅读“帮助”中的应急说明。",
            font=ui.font(8),
            fg=ui.AMBER,
            bg=ui.AMBER_SOFT,
            anchor="w",
            justify="left",
            wraplength=660,
            padx=14,
            pady=10,
        ).pack(fill="x")

    def _settings_card(
        self, parent: tk.Frame, title: str, subtitle: str = ""
    ) -> tk.Frame:
        outer = ui.card(parent)
        outer.pack(fill="x", padx=16, pady=(10, 0))
        body = tk.Frame(outer, bg=ui.CARD)
        body.pack(fill="x", padx=22, pady=18)
        tk.Label(
            body,
            text=title,
            font=ui.font(11, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(anchor="w")
        if subtitle:
            tk.Label(
                body,
                text=subtitle,
                font=ui.font(8),
                fg=ui.MUTED,
                bg=ui.CARD,
                justify="left",
            ).pack(anchor="w", pady=(4, 0))
        content = tk.Frame(body, bg=ui.CARD)
        content.pack(fill="x", pady=(12, 0))
        return content

    def _build_settings(self, parent: tk.Frame) -> None:
        # 解锁方式
        content = self._settings_card(
            parent, "解锁方式", "选择锁定后如何恢复鼠标。人脸是便利功能，密码始终作为兜底。"
        )
        self.mode_var = tk.StringVar(value=self.cfg.unlock_mode)
        modes = (
            ("password", "密码解锁", "按组合键呼出密码框，输入正确密码后解锁。"),
            (
                "face",
                "人脸自动解锁",
                "锁定后自动识别人脸，连续匹配成功后自动解锁；也可按组合键改用密码。",
            ),
        )
        for value, title, desc in modes:
            row = tk.Frame(content, bg=ui.CARD)
            row.pack(fill="x", pady=(2, 6))
            ttk.Radiobutton(
                row,
                text=title,
                value=value,
                variable=self.mode_var,
                style="Card.TRadiobutton",
                command=self._on_mode_change,
            ).pack(anchor="w")
            tk.Label(
                row,
                text=desc,
                font=ui.font(8),
                fg=ui.MUTED,
                bg=ui.CARD,
                wraplength=620,
                justify="left",
            ).pack(anchor="w", padx=(24, 0), pady=(2, 0))

        # 组合键
        content = self._settings_card(
            parent,
            "解锁组合键",
            "锁定时仍可通过该组合键呼出密码框。建议使用不常用的组合。",
        )
        row = tk.Frame(content, bg=ui.CARD)
        row.pack(fill="x")
        self.hotkey_chip = ui.chip(row, "Ctrl + Alt + L", size=10)
        self.hotkey_chip.pack(side="left", ipady=3)
        self.record_button = ttk.Button(
            row, text="重新录制", style="Ghost.TButton", command=self._start_record
        )
        self.record_button.pack(side="left", padx=(14, 0))
        self.record_hint = tk.Label(
            row,
            text="至少包含 Ctrl 或 Alt，再加字母、数字、F1-F12、方向键等",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.CARD,
        )
        self.record_hint.pack(side="left", padx=(14, 0))

        # 人脸
        content = self._settings_card(
            parent,
            "人脸识别",
            "画面只在本机内存中处理，不保存照片、不上传。识别阈值越低越严格。",
        )
        row = tk.Frame(content, bg=ui.CARD)
        row.pack(fill="x")
        self.face_status_label = tk.Label(
            row,
            text="未录入",
            font=ui.font(10, "bold"),
            fg=ui.MUTED,
            bg=ui.CARD,
            wraplength=380,
            justify="left",
        )
        self.face_status_label.pack(side="left")
        self.delete_face_button = ttk.Button(
            row, text="删除模型", style="Danger.TButton", command=self._delete_face
        )
        self.delete_face_button.pack(side="right")
        self.enroll_button = ttk.Button(
            row,
            text="录入 / 重新录入",
            style="Ghost.TButton",
            command=lambda: self._open_enroll(required=False),
        )
        self.enroll_button.pack(side="right", padx=(0, 10))

        threshold_row = tk.Frame(content, bg=ui.CARD)
        threshold_row.pack(fill="x", pady=(14, 0))
        tk.Label(
            threshold_row,
            text="识别阈值",
            font=ui.font(9),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(side="left")
        self.threshold_var = tk.DoubleVar(value=self.cfg.face_threshold)
        self.threshold_scale = ttk.Scale(
            threshold_row,
            from_=30,
            to=95,
            variable=self.threshold_var,
            style="Card.Horizontal.TScale",
            length=260,
            command=self._on_threshold_move,
        )
        self.threshold_scale.pack(side="left", padx=(12, 0))
        self.threshold_scale.bind("<ButtonRelease-1>", self._on_threshold_commit)
        self.threshold_value = tk.Label(
            threshold_row,
            text=str(self.cfg.face_threshold),
            font=ui.font(9, "bold"),
            fg=ui.ACCENT,
            bg=ui.CARD,
            width=4,
        )
        self.threshold_value.pack(side="left", padx=(8, 0))
        tk.Label(
            threshold_row,
            text="误识别就调低，识别不出就调高",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.CARD,
        ).pack(side="left", padx=(8, 0))

        camera_row = tk.Frame(content, bg=ui.CARD)
        camera_row.pack(fill="x", pady=(12, 0))
        tk.Label(
            camera_row, text="摄像头", font=ui.font(9), fg=ui.TEXT, bg=ui.CARD
        ).pack(side="left")
        self.camera_var = tk.StringVar()
        self.camera_combo = ttk.Combobox(
            camera_row,
            textvariable=self.camera_var,
            values=["自动检测", "0", "1", "2", "3", "4"],
            state="readonly",
            width=10,
            style="Card.TCombobox",
        )
        self.camera_combo.pack(side="left", padx=(12, 0))
        self.camera_combo.bind("<<ComboboxSelected>>", self._on_camera_change)
        tk.Label(
            camera_row,
            text="自动检测会依次尝试 0-4 号摄像头",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.CARD,
        ).pack(side="left", padx=(10, 0))

        # 锁定选项
        content = self._settings_card(parent, "锁定选项")
        row = tk.Frame(content, bg=ui.CARD)
        row.pack(fill="x")
        tk.Label(
            row,
            text="锁定前倒计时",
            font=ui.font(9),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(side="left")
        self.countdown_var = tk.StringVar(value=str(self.cfg.countdown))
        combo = ttk.Combobox(
            row,
            textvariable=self.countdown_var,
            values=["0", "1", "2", "3", "4", "5"],
            state="readonly",
            width=5,
            style="Card.TCombobox",
        )
        combo.pack(side="left", padx=(10, 0))
        combo.bind("<<ComboboxSelected>>", self._on_countdown_change)
        tk.Label(
            row,
            text="秒（0 表示立即锁定）",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.CARD,
        ).pack(side="left", padx=(8, 0))

        self.block_var = tk.BooleanVar(value=self.cfg.block_switch_keys)
        ttk.Checkbutton(
            content,
            text="锁定时屏蔽 Win、Alt+Tab、Alt+F4、Ctrl+Esc 等切换快捷键",
            variable=self.block_var,
            style="Card.TCheckbutton",
            command=self._on_block_toggle,
        ).pack(anchor="w", pady=(10, 0))
        tk.Label(
            content,
            text="Ctrl+Shift+Esc 不会被屏蔽，用于紧急退出。",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.CARD,
        ).pack(anchor="w", padx=(24, 0))

        # 安全
        content = self._settings_card(
            parent,
            "密码",
            "密码只保存 PBKDF2 加盐哈希，程序无法找回原密码。",
        )
        ttk.Button(
            content,
            text="修改密码",
            style="Ghost.TButton",
            command=self._open_change_password,
        ).pack(anchor="w")

        spacer = tk.Frame(parent, bg=ui.BG, height=18)
        spacer.pack(fill="x")

    def _build_help(self, parent: tk.Frame) -> None:
        wrap = tk.Frame(parent, bg=ui.BG)
        wrap.pack(fill="both", expand=True, padx=8, pady=8)
        text = tk.Text(
            wrap,
            bg=ui.BG,
            fg=ui.TEXT,
            relief="flat",
            bd=0,
            wrap="word",
            font=ui.font(9),
            padx=18,
            pady=12,
            spacing1=2,
            spacing3=4,
            cursor="arrow",
        )
        scrollbar = ttk.Scrollbar(wrap, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        text.tag_configure("h", font=ui.font(12, "bold"), foreground=ui.TEXT, spacing1=12, spacing3=4)
        text.tag_configure("b", font=ui.font(9, "bold"), foreground=ui.TEXT)
        text.tag_configure("muted", foreground=ui.MUTED)
        text.tag_configure("warn", foreground=ui.RED)
        text.tag_configure("code", font=("Consolas", 9), foreground=ui.ACCENT)

        def add(value: str, tag: str | None = None) -> None:
            text.insert("end", value, tag or ())

        add("使用步骤\n", "h")
        add("1. 在“设置”中选择解锁方式，确认组合键和密码。\n")
        add("2. 回到主页，点击“开始锁定鼠标”。\n")
        add("3. 锁定后鼠标全局失效；按组合键输入密码，或正对摄像头等待识别。\n")
        add("4. 解锁成功后鼠标立即恢复。\n")

        add("人脸解锁\n", "h")
        add("在“设置 → 人脸识别”中点击“录入 / 重新录入”，正对摄像头采集约 36 张样本。\n")
        add("锁定后程序会自动识别；连续匹配 3 次即解锁。识别失败时可按组合键改用密码。\n")
        add("注意：人脸识别没有活体检测，照片可能欺骗，不能作为高安全场景的认证手段。\n", "muted")

        add("忘记密码 / 紧急退出\n", "h")
        add("锁定时键盘仍然可用，因此可以：\n")
        add("· 按 Ctrl+Shift+Esc 打开任务管理器，用方向键和 Tab 选中本程序并结束任务；\n")
        add("· 或按 Ctrl+Alt+Del 选择注销 / 重启。\n")
        add("结束进程后鼠标会立即恢复。重新打开程序后，如需重设密码，可删除 ")
        add("data/config.json", "code")
        add("（会同时失去人脸模型与密码）。\n", "muted")

        add("隐私说明\n", "h")
        add("· 摄像头画面只在本机内存中处理，不保存、不上传；只保存训练后的 LBPH 模型。\n")
        add("· 配置文件中只保存密码的 PBKDF2 加盐哈希，不保存明文。\n")
        add("· 程序不联网，不申请管理员权限。\n")

        add("限制\n", "h")
        add("· 程序不拦截键盘，任务管理器可以结束它，因此它是自律工具，不是防破解软件。\n")
        add("· 多显示器时遮罩只覆盖主屏；锁定时鼠标会被移到主屏中央。\n")
        add("· 某些以管理员权限运行的窗口可能不受本程序鼠标钩子影响。\n")
        add("· 人脸模型与光线、角度有关，换环境后可能需要重新录入。\n", "muted")

        text.configure(state="disabled")

    # ------------------------------------------------------------------ 状态刷新
    def _refresh(self) -> None:
        hotkey = parse_hotkey(self.cfg.hotkey)
        mode_text = "人脸自动解锁" if self.cfg.unlock_mode == "face" else "密码解锁"
        self.mode_chip.configure(text="人脸" if self.cfg.unlock_mode == "face" else "密码")
        self.hotkey_home_chip.configure(text=hotkey.label)
        self.hotkey_chip.configure(text=hotkey.label)
        self.mode_var.set(self.cfg.unlock_mode)

        if not self.face_ok:
            face_text = "组件未安装"
            face_fg, face_bg = ui.RED, ui.RED_SOFT
        elif self.face_service.has_model():
            face_text = "已录入"
            face_fg, face_bg = ui.GREEN, ui.GREEN_SOFT
        else:
            face_text = "未录入"
            face_fg, face_bg = ui.MUTED, "#F1F5F9"
        self.face_home_chip.configure(text=face_text, fg=face_fg, bg=face_bg)
        self.face_status_label.configure(
            text=face_text if self.face_ok else f"不可用：{self.face_reason}",
            fg=face_fg,
        )

        can_face = self.face_ok
        self.enroll_button.configure(state="normal" if can_face else "disabled")
        self.delete_face_button.configure(
            state="normal"
            if can_face and self.face_service.has_model()
            else "disabled"
        )
        self.threshold_scale.configure(state="normal" if can_face else "disabled")
        self.camera_combo.configure(state="readonly" if can_face else "disabled")

        camera_value = "自动检测" if self.cfg.camera_index < 0 else str(self.cfg.camera_index)
        self.camera_var.set(camera_value)
        self.threshold_var.set(self.cfg.face_threshold)
        self.threshold_value.configure(text=str(self.cfg.face_threshold))
        self.countdown_var.set(str(self.cfg.countdown))
        self.block_var.set(self.cfg.block_switch_keys)

        self.header_status.configure(text="● 未锁定", fg=ui.GREEN, bg=ui.GREEN_SOFT)
        self.state_title.configure(text="未锁定")
        self.state_sub.configure(text="点击下方按钮，开始一段不被打断的时间")
        self.state_dot.itemconfigure(self._dot, fill=ui.GREEN)

        if self.cfg.unlock_mode == "face" and not self.face_service.has_model():
            self.state_sub.configure(
                text="当前为人脸模式，但尚未录入人脸；锁定前请先录入或切换为密码"
            )

    def _toast(self, text: str) -> None:
        if self._toast_after:
            try:
                self.root.after_cancel(self._toast_after)
            except tk.TclError:
                pass
        self.footer.configure(text=text, fg=ui.GREEN)
        self._toast_after = self.root.after(2600, self._reset_footer)

    def _reset_footer(self) -> None:
        self._toast_after = None
        if not self._quitting:
            self.footer.configure(
                text="配置文件与人脸模型仅保存在本机 data 目录", fg=ui.FAINT
            )

    # ------------------------------------------------------------------ 钩子
    def _start_hooks(self) -> None:
        try:
            hotkey = parse_hotkey(self.cfg.hotkey)
            self.hooks = InputHooks(
                self.events,
                self.locked_event,
                hotkey,
                block_switch_keys=self.cfg.block_switch_keys,
            )
            self.hooks.start()
        except (HookError, HotkeyError) as exc:
            self.hooks = None
            messagebox.showerror(
                "无法启动",
                f"无法安装全局键鼠钩子：{exc}\n\n程序将退出。",
            )
            self._quitting = True
            self.root.after(50, self.root.destroy)

    def _poll(self) -> None:
        if self._quitting:
            return
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "hotkey":
                    self._on_hotkey()
                elif kind == "record":
                    self._on_record(payload)
                elif kind == "record_cancel":
                    self._stop_record(cancelled=True)
        except queue.Empty:
            pass
        self._poll_face()
        self._poll_after = self.root.after(50, self._poll)

    # ------------------------------------------------------------------ 首次设置
    def _maybe_first_run(self) -> None:
        if self.cfg.setup_done and self.cfg.has_password:
            return
        self.setup_dialog = SetupDialog(self)

    def _on_setup_complete(self) -> None:
        self.setup_dialog = None
        self._refresh()
        if self.cfg.unlock_mode == "face" and not self._face_ready():
            messagebox.showinfo(
                "录入人脸",
                "已保存设置。人脸模式需要先录入人脸，接下来打开录入窗口；\n"
                "如果取消录入，会自动切换回密码解锁。",
            )
            self._open_enroll(required=True)

    def _face_ready(self) -> bool:
        return bool(self.face_ok and self.face_service.has_model())

    # ------------------------------------------------------------------ 设置事件
    def _on_mode_change(self) -> None:
        value = self.mode_var.get()
        if value == "face":
            if not self.face_ok:
                messagebox.showwarning(
                    "人脸组件不可用",
                    f"{self.face_reason}\n\n请先运行 setup.bat 安装依赖。",
                )
                self.mode_var.set(self.cfg.unlock_mode)
                return
            if not self.face_service.has_model():
                if not messagebox.askyesno(
                    "尚未录入人脸",
                    "使用人脸解锁前需要先录入人脸。现在开始录入吗？",
                ):
                    self.mode_var.set(self.cfg.unlock_mode)
                    return
                self.cfg.unlock_mode = "face"
                self._save_config()
                self._open_enroll(required=True)
                return
        self.cfg.unlock_mode = value
        self._save_config("解锁方式已更新")

    def _on_threshold_move(self, value: str) -> None:
        try:
            self.threshold_value.configure(text=str(int(float(value))))
        except (TypeError, ValueError):
            pass

    def _on_threshold_commit(self, _event=None) -> None:
        self.cfg.face_threshold = int(round(self.threshold_var.get()))
        self.face_service.threshold = self.cfg.face_threshold
        self._save_config("识别阈值已保存")

    def _on_camera_change(self, _event=None) -> None:
        value = self.camera_var.get()
        self.cfg.camera_index = -1 if value == "自动检测" else int(value)
        self.face_service.camera_index = self.cfg.camera_index
        self._save_config("摄像头设置已保存")

    def _on_countdown_change(self, _event=None) -> None:
        try:
            self.cfg.countdown = int(self.countdown_var.get())
        except ValueError:
            self.cfg.countdown = 3
        self._save_config("倒计时已保存")

    def _on_block_toggle(self) -> None:
        self.cfg.block_switch_keys = bool(self.block_var.get())
        self._save_config("快捷键屏蔽设置已保存")

    def _open_change_password(self) -> None:
        if self.password_dialog and not self.password_dialog.closed:
            self.password_dialog.focus()
            return
        self.password_dialog = ChangePasswordDialog(self)

    def _open_enroll(self, required: bool) -> None:
        if not self.face_ok:
            messagebox.showwarning(
                "人脸组件不可用",
                f"{self.face_reason}\n\n请先运行 setup.bat 安装 opencv-contrib-python 与 Pillow。",
            )
            if required and not self.face_service.has_model():
                self.cfg.unlock_mode = "password"
                self._save_config()
            return
        if self.enroll_dialog and not self.enroll_dialog.closed:
            self.enroll_dialog.focus()
            return
        self.enroll_dialog = EnrollDialog(self, required=required)

    def _on_enroll_finished(self, success: bool, count: int) -> None:
        self.enroll_dialog = None
        if success:
            self.cfg.camera_index = self.face_service.resolved_camera_index
            self.cfg.face_threshold = int(round(self.threshold_var.get()))
            self.face_service.threshold = self.cfg.face_threshold
            self._save_config(f"人脸录入成功，共 {count} 张样本")
        elif not self.face_service.has_model():
            if self.cfg.unlock_mode == "face":
                self.cfg.unlock_mode = "password"
                self._save_config("未完成人脸录入，已切换为密码解锁")
            else:
                self._refresh()
        else:
            self._refresh()

    def _delete_face(self) -> None:
        if not self.face_service.has_model():
            return
        if not messagebox.askyesno(
            "删除人脸模型",
            "确定删除已录入的人脸模型吗？\n删除后人脸解锁将不可用。",
        ):
            return
        try:
            self.face_service.delete_model()
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc))
            return
        if self.cfg.unlock_mode == "face":
            self.cfg.unlock_mode = "password"
        self._save_config("人脸模型已删除")

    # ------------------------------------------------------------------ 组合键录制
    def _start_record(self) -> None:
        if self.locked or not self.hooks:
            return
        self._recording = True
        self.hooks.recording = True
        self.record_button.configure(state="disabled", text="请按键…")
        self.record_hint.configure(
            text="等待组合键… 按 Esc 取消", fg=ui.ACCENT
        )
        if self._record_after:
            try:
                self.root.after_cancel(self._record_after)
            except tk.TclError:
                pass
        self._record_after = self.root.after(8000, self._record_timeout)

    def _on_record(self, combo: str) -> None:
        if not self._recording:
            return
        try:
            hotkey = parse_hotkey(combo)
        except HotkeyError as exc:
            self._stop_record()
            self.record_hint.configure(text=str(exc), fg=ui.RED)
            self._toast(str(exc))
            return
        self.cfg.hotkey = hotkey.canonical
        if self.hooks:
            self.hooks.update_hotkey(hotkey)
        self._stop_record()
        self._save_config(f"组合键已更新为 {hotkey.label}")
        self.record_hint.configure(
            text="已更新。请使用 Ctrl 或 Alt 加一个主键",
            fg=ui.FAINT,
        )

    def _record_timeout(self) -> None:
        self._record_after = None
        if self._recording:
            self._stop_record(cancelled=True)
            self.record_hint.configure(text="录制超时，请重试", fg=ui.RED)

    def _stop_record(self, cancelled: bool = False) -> None:
        if not self._recording:
            return
        self._recording = False
        if self.hooks:
            self.hooks.recording = False
        self.record_button.configure(state="normal", text="重新录制")
        if self._record_after:
            try:
                self.root.after_cancel(self._record_after)
            except tk.TclError:
                pass
            self._record_after = None
        if cancelled:
            self.record_hint.configure(text="已取消录制", fg=ui.FAINT)

    # ------------------------------------------------------------------ 锁定
    def _begin_lock(self) -> None:
        if self.locked:
            return
        if not (self.cfg.setup_done and self.cfg.has_password):
            self.setup_dialog = SetupDialog(self)
            return
        if self.cfg.unlock_mode == "face" and not self._face_ready():
            if messagebox.askyesno(
                "人脸不可用",
                "当前选的是人脸解锁，但人脸尚未录入或组件不可用。\n"
                "是否改用密码解锁并继续？",
            ):
                self.cfg.unlock_mode = "password"
                self._save_config()
            else:
                return
        if self.cfg.countdown > 0:
            self._countdown = CountdownOverlay(
                self.root,
                self.cfg.countdown,
                on_done=self._do_lock,
                on_cancel=self._cancel_countdown,
            )
        else:
            self._do_lock()

    def _cancel_countdown(self) -> None:
        self._countdown = None

    def _do_lock(self) -> None:
        if self.locked:
            return
        self._countdown = None
        if self._recording:
            self._stop_record(cancelled=True)
        self._pw_fails = 0
        self._pw_block_until = 0.0
        self._face_success = False
        self.locked = True
        self.locked_event.set()
        move_cursor_to_center()
        self.root.withdraw()
        try:
            self.overlay = LockOverlay(
                self.root,
                hotkey_label=parse_hotkey(self.cfg.hotkey).label,
                face_mode=self.cfg.unlock_mode == "face" and self._face_ready(),
            )
        except Exception as exc:
            self.locked = False
            self.locked_event.clear()
            self.root.deiconify()
            messagebox.showerror("锁定失败", f"无法创建锁定遮罩：{exc}")
            return
        if self.cfg.unlock_mode == "face" and self._face_ready():
            self._start_face()

    def _on_hotkey(self) -> None:
        if not self.locked:
            return
        if self.pwd_dialog and not self.pwd_dialog.closed:
            self.pwd_dialog.focus()
            return
        self._open_password()

    def _open_password(self) -> None:
        if not self.locked or not self.overlay:
            return
        self._stop_face()
        subtitle = (
            "人脸识别已暂停，请输入本机解锁密码"
            if self.cfg.unlock_mode == "face"
            else "请输入本机解锁密码"
        )
        self.pwd_dialog = PasswordDialog(
            self.overlay.top,
            verify=self._verify_password,
            on_success=self._unlock,
            on_close=self._on_password_closed,
            subtitle=subtitle,
        )

    def _on_password_closed(self) -> None:
        self.pwd_dialog = None
        if self.locked and self.cfg.unlock_mode == "face" and self.overlay:
            self.overlay.set_hint(
                "请正对摄像头，识别成功后自动解锁\n也可按 "
                + parse_hotkey(self.cfg.hotkey).label
                + " 使用密码"
            )
            self._start_face()

    def _verify_password(self, password: str) -> tuple[bool, str]:
        now = time.monotonic()
        if now < self._pw_block_until:
            remain = max(1, int(self._pw_block_until - now) + 1)
            return False, f"错误次数过多，请等待 {remain} 秒后再试"
        if self.cfg.verify_password(password):
            self._pw_fails = 0
            return True, ""
        self._pw_fails += 1
        if self._pw_fails >= 5:
            self._pw_fails = 0
            self._pw_block_until = now + 30
            return False, "密码错误。连续错误 5 次，请等待 30 秒后再试"
        return False, f"密码错误，还可尝试 {5 - self._pw_fails} 次"

    def _unlock(self) -> None:
        if not self.locked:
            return
        self.locked = False
        self.locked_event.clear()
        self._stop_face()
        if self.pwd_dialog:
            self.pwd_dialog.close()
            self.pwd_dialog = None
        if self.overlay:
            self.overlay.close()
            self.overlay = None
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._pw_fails = 0
        self._pw_block_until = 0.0
        self._refresh()
        self._toast("已解锁")

    # ------------------------------------------------------------------ 人脸线程
    def _start_face(self) -> None:
        if not self.locked or not self.overlay or not self._face_ready():
            return
        self._stop_face()
        self._face_success = False
        stop_event = threading.Event()
        frames: queue.Queue = queue.Queue(maxsize=1)
        events: queue.Queue = queue.Queue()
        self.face_stop = stop_event
        self.face_frames = frames
        self.face_events = events
        service = self.face_service

        def report(kind: str, payload: object) -> None:
            if kind == "frame":
                try:
                    frames.put_nowait(payload)
                except queue.Full:
                    pass
            else:
                events.put((kind, payload))

        def preview(frame, _faces) -> None:
            try:
                frames.put_nowait(frame)
            except queue.Full:
                pass

        self.face_thread = threading.Thread(
            target=service.recognize,
            args=(stop_event, report, preview),
            name="face-recognize",
            daemon=True,
        )
        self.face_thread.start()
        self.overlay.set_face_status("正在启动摄像头…")

    def _poll_face(self) -> None:
        if not self.locked:
            return
        frames = self.face_frames
        events = self.face_events
        if frames is None or events is None:
            return
        try:
            frame = frames.get_nowait()
            if self.overlay:
                self.overlay.show_frame(frame)
        except queue.Empty:
            pass
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "status":
                    if self.overlay:
                        self.overlay.set_face_status(str(payload))
                elif kind == "progress":
                    hits, required = payload
                    if self.overlay:
                        self.overlay.set_face_status(
                            f"识别中… {hits}/{required}", ui.LOCK_ACCENT
                        )
                elif kind == "success":
                    if self._face_success:
                        continue
                    self._face_success = True
                    if self.overlay:
                        self.overlay.set_face_status(
                            "识别成功，正在解锁…", ui.GREEN
                        )
                    self.root.after(180, self._unlock)
                elif kind == "error":
                    if self.overlay:
                        self.overlay.set_face_status(str(payload), ui.RED)
                        self.overlay.set_hint(
                            "摄像头不可用，请按 "
                            + parse_hotkey(self.cfg.hotkey).label
                            + " 使用密码解锁"
                        )
                elif kind == "camera":
                    if self.overlay:
                        self.overlay.set_face_status(f"摄像头 #{payload} 已启动")
                elif kind == "stopped":
                    pass
        except queue.Empty:
            pass

    def _stop_face(self) -> None:
        stop_event = self.face_stop
        thread = self.face_thread
        self.face_stop = None
        self.face_thread = None
        self.face_frames = None
        self.face_events = None
        if stop_event:
            stop_event.set()
        if thread and thread.is_alive():
            thread.join(timeout=1.2)

    # ------------------------------------------------------------------ 关闭
    def _on_close(self) -> None:
        if self.locked:
            return
        self._quitting = True
        if self._record_after:
            try:
                self.root.after_cancel(self._record_after)
            except tk.TclError:
                pass
        if self._toast_after:
            try:
                self.root.after_cancel(self._toast_after)
            except tk.TclError:
                pass
        if self._poll_after:
            try:
                self.root.after_cancel(self._poll_after)
            except tk.TclError:
                pass
        self._stop_face()
        if self.hooks:
            self.hooks.stop()
            self.hooks = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


# ---------------------------------------------------------------------- 首次设置
class SetupDialog:
    def __init__(self, app: MouseLockApp) -> None:
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title("首次设置 · 鼠标锁")
        self.top.configure(bg=ui.BG)
        self.top.resizable(False, False)
        width, height = 560, 540
        self.top.geometry(f"{width}x{height}")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self._cancel)

        wrap = tk.Frame(self.top, bg=ui.CARD)
        wrap.pack(fill="both", expand=True, padx=16, pady=16)
        tk.Label(
            wrap,
            text="设置解锁密码",
            font=ui.font(17, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(anchor="w", padx=26, pady=(22, 4))
        tk.Label(
            wrap,
            text="密码用于锁定后恢复鼠标。程序只保存加盐哈希，无法找回，请务必记住。",
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.CARD,
            wraplength=460,
            justify="left",
        ).pack(anchor="w", padx=26)

        form = tk.Frame(wrap, bg=ui.CARD)
        form.pack(fill="x", padx=26, pady=(18, 0))
        tk.Label(form, text="密码（至少 4 位）", font=ui.font(9), fg=ui.TEXT, bg=ui.CARD).pack(anchor="w")
        self.password = self._entry(form)
        tk.Label(form, text="确认密码", font=ui.font(9), fg=ui.TEXT, bg=ui.CARD).pack(anchor="w", pady=(10, 0))
        self.confirm = self._entry(form)

        tk.Label(
            wrap,
            text="解锁方式",
            font=ui.font(10, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(anchor="w", padx=26, pady=(18, 0))
        self.mode_var = tk.StringVar(value="password")
        tk.Radiobutton(
            wrap,
            text="密码解锁（推荐，先完成设置）",
            variable=self.mode_var,
            value="password",
            font=ui.font(9),
            fg=ui.TEXT,
            bg=ui.CARD,
            activebackground=ui.CARD,
            selectcolor=ui.CARD,
            anchor="w",
        ).pack(anchor="w", padx=26, pady=(6, 0))
        tk.Radiobutton(
            wrap,
            text="人脸自动解锁（保存后立即录入人脸）",
            variable=self.mode_var,
            value="face",
            font=ui.font(9),
            fg=ui.TEXT,
            bg=ui.CARD,
            activebackground=ui.CARD,
            selectcolor=ui.CARD,
            anchor="w",
        ).pack(anchor="w", padx=26, pady=(2, 0))

        self.error = tk.Label(
            wrap, text="", font=ui.font(9), fg=ui.RED, bg=ui.CARD, wraplength=460, justify="left"
        )
        self.error.pack(anchor="w", padx=26, pady=(10, 0))

        buttons = tk.Frame(wrap, bg=ui.CARD)
        buttons.pack(side="bottom", fill="x", padx=26, pady=18)
        ttk.Button(
            buttons, text="保存并进入", style="Accent.TButton", command=self._save
        ).pack(side="right")
        ttk.Button(
            buttons, text="退出", style="Ghost.TButton", command=self._cancel
        ).pack(side="right", padx=(0, 10))

        self.top.update_idletasks()
        x = app.root.winfo_rootx() + max(0, (app.root.winfo_width() - width) // 2)
        y = app.root.winfo_rooty() + max(0, (app.root.winfo_height() - height) // 2)
        self.top.geometry(f"{width}x{height}+{x}+{y}")
        self.top.after(80, self.password.focus_set)
        self.top.bind("<Return>", lambda _e: self._save())
        self.top.bind("<Escape>", lambda _e: self._cancel())

    def _entry(self, parent: tk.Misc) -> tk.Entry:
        entry = tk.Entry(
            parent,
            show="●",
            font=ui.font(11),
            relief="flat",
            bg="#F8FAFC",
            fg=ui.TEXT,
            highlightbackground=ui.BORDER,
            highlightcolor=ui.ACCENT,
            highlightthickness=1,
        )
        entry.pack(fill="x", pady=(6, 0), ipady=7)
        return entry

    def _save(self) -> None:
        password = self.password.get()
        confirm = self.confirm.get()
        if len(password) < 4:
            self.error.configure(text="密码至少需要 4 个字符")
            return
        if password != confirm:
            self.error.configure(text="两次输入的密码不一致")
            return
        self.app.cfg.set_password(password)
        self.app.cfg.unlock_mode = self.mode_var.get()
        self.app.cfg.setup_done = True
        if not self.app._save_config():
            return
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        self.app._on_setup_complete()

    def _cancel(self) -> None:
        self.app._on_close()


# ---------------------------------------------------------------------- 密码修改
class ChangePasswordDialog:
    def __init__(self, app: MouseLockApp) -> None:
        self.app = app
        self.closed = False
        self.top = tk.Toplevel(app.root)
        self.top.title("修改密码")
        self.top.configure(bg=ui.BG)
        self.top.resizable(False, False)
        width, height = 440, 380
        self.top.geometry(f"{width}x{height}")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self.close)

        body = tk.Frame(self.top, bg=ui.CARD)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            body, text="修改解锁密码", font=ui.font(14, "bold"), fg=ui.TEXT, bg=ui.CARD
        ).pack(anchor="w", padx=22, pady=(18, 12))

        self.old = self._field(body, "当前密码")
        self.new = self._field(body, "新密码（至少 4 位）")
        self.confirm = self._field(body, "确认新密码")
        self.error = tk.Label(
            body, text="", font=ui.font(9), fg=ui.RED, bg=ui.CARD, anchor="w"
        )
        self.error.pack(fill="x", padx=22, pady=(8, 0))

        buttons = tk.Frame(body, bg=ui.CARD)
        buttons.pack(side="bottom", fill="x", padx=22, pady=16)
        ttk.Button(
            buttons, text="保存", style="Accent.TButton", command=self._save
        ).pack(side="right")
        ttk.Button(
            buttons, text="取消", style="Ghost.TButton", command=self.close
        ).pack(side="right", padx=(0, 10))
        self.top.bind("<Return>", lambda _e: self._save())
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.after(80, self.old.focus_set)

    def _field(self, parent: tk.Misc, label: str) -> tk.Entry:
        tk.Label(
            parent, text=label, font=ui.font(9), fg=ui.TEXT, bg=ui.CARD
        ).pack(anchor="w", padx=22, pady=(6, 0))
        entry = tk.Entry(
            parent,
            show="●",
            font=ui.font(11),
            relief="flat",
            bg="#F8FAFC",
            fg=ui.TEXT,
            highlightbackground=ui.BORDER,
            highlightcolor=ui.ACCENT,
            highlightthickness=1,
        )
        entry.pack(fill="x", padx=22, pady=(4, 0), ipady=7)
        return entry

    def _save(self) -> None:
        if not self.app.cfg.verify_password(self.old.get()):
            self.error.configure(text="当前密码不正确")
            return
        new = self.new.get()
        if len(new) < 4:
            self.error.configure(text="新密码至少需要 4 个字符")
            return
        if new != self.confirm.get():
            self.error.configure(text="两次输入的新密码不一致")
            return
        self.app.cfg.set_password(new)
        if not self.app._save_config():
            return
        self.app._toast("密码已更新")
        self.close()

    def focus(self) -> None:
        self.top.lift()
        self.old.focus_set()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.app.password_dialog = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()


# ---------------------------------------------------------------------- 人脸录入
class EnrollDialog:
    def __init__(self, app: MouseLockApp, required: bool = False) -> None:
        self.app = app
        self.required = required
        self.closed = False
        self._running = False
        self._finished = False
        self._cancel = threading.Event()
        self._events: queue.Queue = queue.Queue(maxsize=6)
        self._photo = None
        self._poll_after = None

        self.top = tk.Toplevel(app.root)
        self.top.title("录入人脸")
        self.top.configure(bg=ui.BG)
        self.top.resizable(False, False)
        width, height = 640, 640
        self.top.geometry(f"{width}x{height}")
        self.top.transient(app.root)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self._close)

        body = tk.Frame(self.top, bg=ui.CARD)
        body.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            body,
            text="录入人脸",
            font=ui.font(15, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(anchor="w", padx=24, pady=(18, 4))
        tk.Label(
            body,
            text="正对摄像头，保持光线均匀。采集约 36 张样本，过程中请保持不动。",
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.CARD,
        ).pack(anchor="w", padx=24)

        self.preview_box = tk.Frame(
            body, bg="#050A14", width=520, height=340,
            highlightbackground=ui.BORDER, highlightthickness=1,
        )
        self.preview_box.pack(padx=24, pady=14)
        self.preview_box.pack_propagate(False)
        self.preview = tk.Label(
            self.preview_box,
            text="点击“开始采集”后打开摄像头",
            font=ui.font(9),
            fg="#93A4C0",
            bg="#050A14",
        )
        self.preview.pack(fill="both", expand=True)

        self.status = tk.Label(
            body,
            text="摄像头画面只在本机内存中处理，不保存照片。",
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.CARD,
            anchor="w",
            wraplength=560,
            justify="left",
        )
        self.status.pack(fill="x", padx=24)

        self.progress = ttk.Progressbar(
            body, mode="determinate", maximum=36, length=100
        )
        self.progress.pack(fill="x", padx=24, pady=(10, 0))

        buttons = tk.Frame(body, bg=ui.CARD)
        buttons.pack(side="bottom", fill="x", padx=24, pady=16)
        self.start_button = ttk.Button(
            buttons, text="开始采集", style="Accent.TButton", command=self._start
        )
        self.start_button.pack(side="right")
        ttk.Button(
            buttons, text="关闭", style="Ghost.TButton", command=self._close
        ).pack(side="right", padx=(0, 10))

        self.top.after(80, self._center)
        self._poll_after = self.top.after(60, self._poll)

    def _center(self) -> None:
        self.top.update_idletasks()
        x = self.app.root.winfo_rootx() + max(
            0, (self.app.root.winfo_width() - self.top.winfo_width()) // 2
        )
        y = self.app.root.winfo_rooty() + max(
            0, (self.app.root.winfo_height() - self.top.winfo_height()) // 2
        )
        self.top.geometry(f"+{x}+{y}")

    def _start(self) -> None:
        if self._running:
            return
        self._running = True
        self._cancel.clear()
        self.start_button.configure(state="disabled", text="采集中…")
        self.progress.configure(value=0)
        self.status.configure(text="正在打开摄像头…", fg=ui.MUTED)

        def report(kind: str, payload: object) -> None:
            try:
                self._events.put_nowait((kind, payload))
            except queue.Full:
                # 丢弃旧帧，保证状态事件能进来。
                try:
                    self._events.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._events.put_nowait((kind, payload))
                except queue.Full:
                    pass

        def worker() -> None:
            try:
                self.app.face_service.enroll(report, self._cancel.is_set)
            except FaceError as exc:
                report("error", str(exc))
            except Exception as exc:
                report("error", f"录入失败：{exc}")

        threading.Thread(target=worker, name="face-enroll", daemon=True).start()

    def _poll(self) -> None:
        if self.closed:
            return
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "frame":
                    photo = preview_to_photoimage(payload, 520, 340)
                    if photo is not None:
                        self._photo = photo
                        self.preview.configure(image=photo, text="")
                elif kind == "status":
                    self.status.configure(text=str(payload), fg=ui.MUTED)
                elif kind == "camera":
                    self.status.configure(text=f"摄像头 #{payload} 已启动", fg=ui.GREEN)
                elif kind == "progress":
                    done, total = payload
                    self.progress.configure(value=done, maximum=total)
                    self.status.configure(
                        text=f"正在采集… {done}/{total}", fg=ui.ACCENT
                    )
                elif kind == "done":
                    self._finish(True, int(payload))
                    return
                elif kind == "error":
                    self._fail(str(payload))
        except queue.Empty:
            pass
        self._poll_after = self.top.after(60, self._poll)

    def _fail(self, message: str) -> None:
        self._running = False
        self.start_button.configure(state="normal", text="重新采集")
        self.status.configure(text=message, fg=ui.RED)
        if "取消" not in message:
            messagebox.showerror("录入失败", message, parent=self.top)

    def _finish(self, success: bool, count: int = 0) -> None:
        if self._finished:
            return
        self._finished = True
        self._running = False
        self.app._on_enroll_finished(success, count)
        self._close(silent=True)

    def focus(self) -> None:
        self.top.lift()

    def _close(self, silent: bool = False) -> None:
        if self.closed:
            return
        self.closed = True
        if self._running:
            self._cancel.set()
        if self._poll_after:
            try:
                self.top.after_cancel(self._poll_after)
            except tk.TclError:
                pass
            self._poll_after = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        if not silent and not self._finished:
            self._finished = True
            self.app._on_enroll_finished(False, 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="鼠标锁：全局锁定鼠标的专注工具")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=None,
        help="配置与模型保存目录（默认程序目录下的 data）",
    )
    args = parser.parse_args(argv)

    enable_dpi_awareness()
    set_app_user_model_id()

    instance = SingleInstance()
    if instance.already_running:
        ctypes.windll.user32.MessageBoxW(
            None, "鼠标锁已经在运行了。", "鼠标锁", 0x40
        )
        return 1

    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else DEFAULT_DATA_DIR
    root = tk.Tk()
    try:
        MouseLockApp(root, data_dir)
    except Exception as exc:
        messagebox.showerror("启动失败", f"程序启动失败：{exc}")
        root.destroy()
        instance.close()
        return 1
    try:
        root.mainloop()
    finally:
        instance.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
