"""锁定遮罩、倒计时与密码解锁对话框。"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Callable

import ui


class CountdownOverlay:
    def __init__(
        self,
        parent: tk.Misc,
        seconds: int,
        on_done: Callable[[], None],
        on_cancel: Callable[[], None],
    ) -> None:
        self.parent = parent
        self.seconds = max(0, int(seconds))
        self.on_done = on_done
        self.on_cancel = on_cancel
        self._remaining = self.seconds
        self._after_id = None

        self.top = tk.Toplevel(parent)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=ui.BORDER)
        self.top.attributes("-topmost", True)
        width, height = 400, 230
        self.top.geometry(f"{width}x{height}")
        self._center(width, height)

        body = tk.Frame(self.top, bg=ui.CARD)
        body.pack(fill="both", expand=True, padx=1, pady=1)

        tk.Label(
            body,
            text="即将锁定鼠标",
            font=ui.font(13, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(pady=(26, 4))
        self.number = tk.Label(
            body,
            text=str(self._remaining),
            font=(ui.FONT_FAMILY, 40, "bold"),
            fg=ui.ACCENT,
            bg=ui.CARD,
        )
        self.number.pack()
        tk.Label(
            body,
            text="倒计时结束后鼠标将被锁定，键盘仍可使用",
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.CARD,
        ).pack()
        ttk.Button(
            body, text="取消", style="Ghost.TButton", command=self.cancel
        ).pack(pady=18)

        self.top.deiconify()
        self.top.lift()
        try:
            self.top.grab_set()
        except tk.TclError:
            pass
        self.top.after(50, self.top.focus_force)
        self._tick()

    def _center(self, width: int, height: int) -> None:
        self.parent.update_idletasks()
        x = self.parent.winfo_rootx() + max(0, (self.parent.winfo_width() - width) // 2)
        y = self.parent.winfo_rooty() + max(0, (self.parent.winfo_height() - height) // 2)
        self.top.geometry(f"{width}x{height}+{x}+{y}")

    def _tick(self) -> None:
        if self._remaining <= 0:
            self._finish()
            return
        self._after_id = self.top.after(1000, self._tick)
        self.number.configure(text=str(self._remaining))
        self._remaining -= 1

    def _finish(self) -> None:
        self._after_id = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        self.on_done()

    def cancel(self) -> None:
        if self._after_id:
            try:
                self.top.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        self.on_cancel()


class PasswordDialog:
    def __init__(
        self,
        parent: tk.Misc,
        verify: Callable[[str], tuple[bool, str]],
        on_success: Callable[[], None],
        on_close: Callable[[], None] | None = None,
        subtitle: str = "请输入本机解锁密码",
    ) -> None:
        self.verify = verify
        self.on_success = on_success
        self.on_close = on_close
        self._closed = False
        self._verify_error = ""

        self.top = tk.Toplevel(parent)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=ui.BORDER)
        self.top.attributes("-topmost", True)
        width, height = 460, 330
        self.top.geometry(f"{width}x{height}")
        self._center(parent, width, height)

        body = tk.Frame(self.top, bg=ui.CARD)
        body.pack(fill="both", expand=True, padx=1, pady=1)

        header = tk.Frame(body, bg=ui.CARD)
        header.pack(fill="x", padx=28, pady=(24, 0))
        tk.Label(
            header,
            text="输入密码解锁",
            font=ui.font(15, "bold"),
            fg=ui.TEXT,
            bg=ui.CARD,
        ).pack(side="left")

        tk.Label(
            body,
            text=subtitle,
            font=ui.font(9),
            fg=ui.MUTED,
            bg=ui.CARD,
        ).pack(anchor="w", padx=28, pady=(6, 0))

        self.entry = tk.Entry(
            body,
            show="●",
            font=ui.font(14),
            relief="flat",
            bg="#F8FAFC",
            fg=ui.TEXT,
            insertbackground=ui.ACCENT,
            highlightbackground=ui.BORDER,
            highlightcolor=ui.ACCENT,
            highlightthickness=1,
        )
        self.entry.pack(fill="x", padx=28, pady=(16, 0), ipady=8)
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<Escape>", lambda _e: self.close())

        self.error = tk.Label(
            body,
            text="",
            font=ui.font(9),
            fg=ui.RED,
            bg=ui.CARD,
            anchor="w",
            wraplength=390,
            justify="left",
        )
        self.error.pack(fill="x", padx=28, pady=(8, 0))

        buttons = tk.Frame(body, bg=ui.CARD)
        buttons.pack(fill="x", padx=28, pady=(12, 0))
        ttk.Button(
            buttons, text="取消", style="Ghost.TButton", command=self.close
        ).pack(side="right")
        ttk.Button(
            buttons, text="解锁", style="Accent.TButton", command=self._submit
        ).pack(side="right", padx=(0, 10))

        tk.Label(
            body,
            text="鼠标已锁定，请使用键盘：Enter 解锁 · Esc 取消",
            font=ui.font(8),
            fg=ui.FAINT,
            bg=ui.CARD,
        ).pack(side="bottom", pady=12)

        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.deiconify()
        self.top.lift()
        try:
            self.top.grab_set()
        except tk.TclError:
            pass
        self.top.after(60, self._focus_entry)

    def _focus_entry(self) -> None:
        if self._closed:
            return
        self.top.focus_force()
        self.entry.focus_force()
        self.entry.focus_set()

    def _center(self, parent: tk.Misc, width: int, height: int) -> None:
        parent.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        self.top.geometry(f"{width}x{height}+{x}+{y}")

    def _submit(self, _event=None) -> str:
        if self._closed:
            return "break"
        password = self.entry.get()
        if not password:
            self.error.configure(text="请输入密码")
            return "break"
        try:
            ok, message = self.verify(password)
        except Exception as exc:
            ok, message = False, f"校验失败：{exc}"
        if ok:
            self._closed = True
            try:
                self.top.grab_release()
            except tk.TclError:
                pass
            self.top.destroy()
            self.on_success()
        else:
            self.error.configure(text=message)
            self.entry.delete(0, "end")
            self.entry.focus_set()
        return "break"

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        if self.on_close:
            self.on_close()

    @property
    def closed(self) -> bool:
        return self._closed

    def focus(self) -> None:
        if not self._closed:
            self.top.lift()
            self._focus_entry()


class LockOverlay:
    def __init__(
        self,
        parent: tk.Misc,
        hotkey_label: str,
        face_mode: bool,
    ) -> None:
        self.parent = parent
        self.hotkey_label = hotkey_label
        self.face_mode = face_mode
        self._closed = False
        self._after_id = None
        self._start_time = time.monotonic()
        self._photo = None

        width = parent.winfo_screenwidth()
        height = parent.winfo_screenheight()

        self.top = tk.Toplevel(parent)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=ui.LOCK_BG)
        self.top.attributes("-topmost", True)
        self.top.geometry(f"{width}x{height}+0+0")
        self.top.protocol("WM_DELETE_WINDOW", lambda: None)
        self.top.bind("<Alt-F4>", lambda _e: "break")

        content = tk.Frame(self.top, bg=ui.LOCK_BG)
        content.place(relx=0.5, rely=0.5, anchor="center")

        icon = tk.Canvas(
            content,
            width=96,
            height=96,
            bg=ui.LOCK_BG,
            highlightthickness=0,
            bd=0,
        )
        icon.pack()
        icon.create_arc(
            24,
            4,
            72,
            52,
            start=0,
            extent=180,
            style="arc",
            outline=ui.LOCK_ACCENT,
            width=8,
        )
        icon.create_polygon(
            [26, 42, 70, 42, 78, 50, 78, 80, 70, 88, 26, 88, 18, 80, 18, 50],
            smooth=True,
            fill=ui.LOCK_ACCENT,
            outline="",
        )
        icon.create_oval(42, 58, 54, 70, fill=ui.LOCK_BG, outline="")
        icon.create_rectangle(45, 66, 51, 78, fill=ui.LOCK_BG, outline="")

        tk.Label(
            content,
            text="鼠标已锁定",
            font=(ui.FONT_FAMILY, 27, "bold"),
            fg=ui.LOCK_TEXT,
            bg=ui.LOCK_BG,
        ).pack(pady=(12, 2))
        tk.Label(
            content,
            text="专注模式已开启 · 键盘仍可使用",
            font=ui.font(10),
            fg=ui.LOCK_MUTED,
            bg=ui.LOCK_BG,
        ).pack()

        hint_card = tk.Frame(
            content,
            bg=ui.LOCK_CARD,
            highlightbackground=ui.LOCK_BORDER,
            highlightthickness=1,
            bd=0,
        )
        hint_card.pack(pady=(26, 0), ipadx=26, ipady=16)
        tk.Label(
            hint_card,
            text="解锁方式",
            font=ui.font(8, "bold"),
            fg=ui.LOCK_ACCENT,
            bg=ui.LOCK_CARD,
        ).pack()
        self.hint = tk.Label(
            hint_card,
            text=(
                f"按 {self.hotkey_label} 输入密码"
                if not face_mode
                else f"请正对摄像头，识别成功后自动解锁\n也可按 {self.hotkey_label} 使用密码"
            ),
            font=ui.font(12, "bold"),
            fg=ui.LOCK_TEXT,
            bg=ui.LOCK_CARD,
            justify="center",
        )
        self.hint.pack(pady=(6, 0))

        self.preview_box = None
        self.preview = None
        self.face_status = None
        if face_mode:
            self.preview_box = tk.Frame(
                content,
                bg="#050A14",
                highlightbackground=ui.LOCK_BORDER,
                highlightthickness=1,
                bd=0,
                width=340,
                height=255,
            )
            self.preview_box.pack(pady=(18, 0))
            self.preview_box.pack_propagate(False)
            self.preview = tk.Label(
                self.preview_box,
                text="正在打开摄像头…",
                font=ui.font(9),
                fg=ui.LOCK_MUTED,
                bg="#050A14",
            )
            self.preview.pack(fill="both", expand=True)
            self.face_status = tk.Label(
                content,
                text="",
                font=ui.font(9),
                fg=ui.LOCK_MUTED,
                bg=ui.LOCK_BG,
            )
            self.face_status.pack(pady=(8, 0))

        self.timer = tk.Label(
            content,
            text="已锁定 00:00",
            font=ui.font(9),
            fg=ui.LOCK_MUTED,
            bg=ui.LOCK_BG,
        )
        self.timer.pack(pady=(22, 0))
        tk.Label(
            content,
            text="紧急退出：Ctrl+Shift+Esc 打开任务管理器，结束本程序",
            font=ui.font(8),
            fg="#5B6B85",
            bg=ui.LOCK_BG,
        ).pack(pady=(6, 0))

        self.top.deiconify()
        self.top.lift()
        self.top.after(80, self.top.focus_force)
        self._tick()

    def _tick(self) -> None:
        if self._closed:
            return
        elapsed = int(time.monotonic() - self._start_time)
        minutes, seconds = divmod(elapsed, 60)
        if minutes >= 60:
            hours, minutes = divmod(minutes, 60)
            text = f"已锁定 {hours:02d}:{minutes:02d}:{seconds:02d}"
        else:
            text = f"已锁定 {minutes:02d}:{seconds:02d}"
        self.timer.configure(text=text)
        self._after_id = self.top.after(1000, self._tick)

    def set_hint(self, text: str) -> None:
        if not self._closed:
            self.hint.configure(text=text)

    def set_face_status(self, text: str, color: str = ui.LOCK_MUTED) -> None:
        if not self._closed and self.face_status is not None:
            self.face_status.configure(text=text, fg=color)

    def show_frame(self, frame) -> None:
        if self._closed or self.preview is None:
            return
        from face import preview_to_photoimage

        photo = preview_to_photoimage(frame, 340, 255)
        if photo is None:
            return
        self._photo = photo
        self.preview.configure(image=photo, text="")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._after_id:
            try:
                self.top.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    @property
    def closed(self) -> bool:
        return self._closed
