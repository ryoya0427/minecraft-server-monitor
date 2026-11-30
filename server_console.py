"""Local Java server process and player moderation console."""
from collections import deque
import json
import os
from pathlib import Path
from queue import Full, Queue
import re
import shutil
import socket
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

NAME = re.compile(r"[A-Za-z0-9_]{1,16}")
PLAYERS = re.compile(r"There are \d+ of a max of \d+ players online:\s*(.*)$")


CONSOLE_TEXT = {
    'Server console': ('サーバーコンソール', '服务器控制台'),
    'Start server': ('サーバーを起動', '启动服务器'),
    'Save & stop': ('保存して停止', '保存并停止'),
    'Send': ('送信', '发送'),
    'Banned players': ('BAN 一覧', '封禁名单'),
    'Unban': ('BAN 解除', '解除封禁'),
    'Refresh': ('更新', '刷新'),
    'Server already running': ('サーバーは起動済みです', '服务器已在运行'),
    'Stop the existing console before starting here.': ('既存のサーバーを停止してから起動してください。', '请先停止现有服务器，再从这里启动。'),
    'Install Java for your server.': ('サーバーに必要な Java をインストールしてください。', '请安装服务器所需的 Java。'),
    'Select server JAR': ('サーバー JAR を選択', '选择服务器 JAR'),
    'Choose a JAR in this server folder.': ('このサーバーフォルダーの JAR を選択してください。', '请选择此服务器文件夹中的 JAR。'),
    'Start failed': ('起動失敗', '启动失败'),
    'Stop server?': ('サーバーを停止しますか？', '停止服务器？'),
    'Save the world and stop the server?': ('ワールドを保存してサーバーを停止しますか？', '保存世界并停止服务器？'),
    'Server is running': ('サーバーは稼働中です', '服务器正在运行'),
    'Save and stop the server, then close?': ('サーバーを保存・停止して終了しますか？', '保存并停止服务器后关闭？'),
    'Confirm ban': ('BAN の確認', '确认封禁'),
    'Really ban {name}?': ('{name} を本当に BAN しますか？', '确定封禁 {name}？'),
    'Stopping…': ('停止中…', '正在停止…'),
    'Running here': ('このアプリで稼働中', '正在由此应用运行'),
    'Server not started here': ('このアプリで起動したサーバーはありません', '尚未从此应用启动服务器'),
}

def java_path():
    java_home = os.environ.get("JAVA_HOME")
    candidates = [
        Path.home() / "curseforge/minecraft/Install/runtime/java-runtime-delta/windows-x64/java-runtime-delta/bin/java.exe",
        Path(java_home) / "bin/java.exe" if java_home else None,
    ]
    for path in candidates:
        if path and path.is_file():
            return str(path)
    return shutil.which("java")


def find_loader_args(directory):
    paths = [
        *directory.glob("libraries/net/neoforged/neoforge/*/win_args.txt"),
        *directory.glob("libraries/net/minecraftforge/forge/*/win_args.txt"),
    ]
    return paths[0] if len(paths) == 1 else None


def server_command(directory, java, jar=None):
    if jar is not None:
        if jar.resolve().parent != directory.resolve() or not jar.is_file() or jar.suffix.lower() != ".jar":
            raise ValueError("Invalid server JAR")
        return [java, "-jar", jar.name, "nogui"]
    args = find_loader_args(directory)
    if args is None:
        return None
    options = ["@user_jvm_args.txt"] if (directory / "user_jvm_args.txt").is_file() else []
    return [java, *options, "@" + args.relative_to(directory).as_posix(), "nogui"]


def ban_rows(path):
    try:
        with path.open(encoding="utf-8-sig") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return sorted(
        [(item["name"], str(item.get("reason", ""))) for item in data
         if isinstance(item, dict) and isinstance(item.get("name"), str) and NAME.fullmatch(item["name"])],
        key=lambda item: item[0].casefold(),
    )


class ServerConsole:
    def __init__(self, ui, directory):
        self.ui = ui
        self.directory = directory
        self.process = None
        self.commands = None
        self.lines = deque(maxlen=2000)
        self.console_history = deque(maxlen=2000)
        self.window = None
        self.bans = []
        self.player_list = None
        self.roster_ticks = 0
        self.stopping = False
        self.close_when_stopped = False
        self.last_running = False
        self.state = tk.StringVar()
        self.ui.root.after(300, self.poll)

    def tr(self, english, korean):
        language = self.ui.language_index
        if language == 1:
            return korean
        if language >= 2:
            return CONSOLE_TEXT.get(english, (english, english))[language - 2]
        return english

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    @property
    def can_manage(self):
        return self.running and not self.stopping

    def open(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            return
        window = tk.Toplevel(self.ui.root)
        self.window = window
        window.title(self.tr("Server console", "서버 콘솔"))
        window.geometry("830x500")
        window.minsize(680, 360)
        window.configure(bg="#eaf6ff")
        style = ttk.Style(window)
        style.configure("Console.TFrame", background="#eaf6ff")
        style.configure("Console.TLabel", background="#eaf6ff", foreground="#274d6a")
        style.configure("Console.TButton", padding=(10, 5))
        style.configure("Console.TPanedwindow", background="#eaf6ff")
        style.configure("ConsoleTitle.TLabel", background="#eaf6ff",
                        foreground="#153c58", font=("Segoe UI", 13, "bold"))
        window.attributes("-topmost", True)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)

        bar = ttk.Frame(window, padding=(14, 10), style="Console.TFrame")
        bar.grid(row=0, column=0, sticky="ew")
        ttk.Label(bar, text=self.tr("Server console", "서버 콘솔"),
                  style="ConsoleTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(bar, textvariable=self.state, style="Console.TLabel").grid(
            row=1, column=0, sticky="w")
        bar.columnconfigure(0, weight=1)
        self.start_button = ttk.Button(bar, text=self.tr("Start server", "서버 시작"), command=self.start,
                                       style="Console.TButton")
        self.start_button.grid(row=0, column=1, rowspan=2, padx=(0, 6))
        self.stop_button = ttk.Button(bar, text=self.tr("Save & stop", "저장하고 종료"), command=self.stop,
                                      style="Console.TButton")
        self.stop_button.grid(row=0, column=2, rowspan=2)

        split = ttk.Panedwindow(window, orient="horizontal", style="Console.TPanedwindow")
        split.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 10))
        panel = ttk.Frame(split, style="Console.TFrame")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        split.add(panel, weight=3)
        self.output = tk.Text(panel, state="disabled", wrap="none", font=("Consolas", 9),
                              bg="#152c40", fg="#e6f5ff", relief="flat", padx=10, pady=8,
                              selectbackground="#315d80", selectforeground="#ffffff")
        self.output.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        scroll.grid(row=0, column=1, sticky="ns")
        self.show_lines(list(self.console_history))
        composer = ttk.Frame(panel, style="Console.TFrame")
        composer.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        composer.columnconfigure(0, weight=1)
        self.entry = ttk.Entry(composer)
        self.entry.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.entry.bind("<Return>", lambda _: self.send_entry())
        self.send_button = ttk.Button(composer, text=self.tr("Send", "보내기"),
                                      command=self.send_entry, style="Console.TButton")
        self.send_button.grid(row=0, column=1)

        bans_panel = ttk.Frame(split, padding=(10, 0, 0, 0), style="Console.TFrame")
        split.add(bans_panel, weight=1)
        ttk.Label(bans_panel, text=self.tr("Banned players", "밴 목록"),
                  style="Console.TLabel").pack(anchor="w")
        self.ban_list = tk.Listbox(bans_panel, width=22, exportselection=False, bg="#f8fcff",
                                  fg="#274d6a", selectbackground="#327eae",
                                  highlightthickness=1, highlightbackground="#bfdced", relief="flat")
        self.ban_list.pack(fill="both", expand=True, pady=4)
        row = ttk.Frame(bans_panel, style="Console.TFrame")
        row.pack(fill="x")
        self.unban_button = ttk.Button(row, text=self.tr("Unban", "밴 해제"), command=self.unban,
                                       style="Console.TButton")
        self.unban_button.pack(side="left")
        ttk.Button(row, text=self.tr("Refresh", "새로고침"), command=self.refresh_bans,
                   style="Console.TButton").pack(side="right")
        self.refresh_bans(force=True)

    def show_lines(self, lines):
        if not lines or self.window is None or not self.window.winfo_exists():
            return
        self.output.configure(state="normal")
        was_at_end = self.output.yview()[1] > 0.98
        self.output.insert("end", "\n".join(lines) + "\n")
        count = int(self.output.index("end-1c").split(".")[0])
        if count > 2001:
            self.output.delete("1.0", f"{count - 1999}.0")
        if was_at_end:
            self.output.see("end")
        self.output.configure(state="disabled")

    def server_port_in_use(self):
        settings = self.ui.local_endpoint
        if not settings:
            return False
        try:
            with socket.create_connection((settings[0], int(settings[1])), timeout=0.35):
                return True
        except (OSError, ValueError):
            return False

    def start(self):
        if self.running:
            return
        self.open()
        if self.server_port_in_use():
            messagebox.showinfo(self.tr("Server already running", "이미 서버가 실행 중이에요"),
                                self.tr("Stop the existing console before starting here.",
                                        "기존 서버 콘솔을 종료한 뒤 여기서 시작하세요."), parent=self.window)
            return
        java = java_path()
        if not java:
            messagebox.showerror("Java", self.tr("Install Java for your server.", "서버에 필요한 Java를 설치하세요."),
                                 parent=self.window)
            return
        command = server_command(self.directory, java)
        if command is None:
            chosen = filedialog.askopenfilename(title=self.tr("Select server JAR", "서버 JAR 선택"),
                                                initialdir=self.directory, parent=self.window,
                                                filetypes=[("Minecraft server JAR", "*.jar")])
            if not chosen:
                return
            try:
                command = server_command(self.directory, java, Path(chosen))
            except ValueError:
                messagebox.showerror("Java", self.tr("Choose a JAR in this server folder.",
                                                    "이 서버 폴더 안의 JAR을 선택하세요."), parent=self.window)
                return
        try:
            self.process = subprocess.Popen(
                command, cwd=self.directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            messagebox.showerror(self.tr("Start failed", "시작 실패"), str(error), parent=self.window)
            return
        self.player_list = None
        self.roster_ticks = 0
        self.stopping = False
        self.commands = Queue(maxsize=32)
        self.last_running = True
        self.ui.redraw()
        threading.Thread(target=self.read_output, args=(self.process,), daemon=True).start()
        threading.Thread(target=self.write_commands, args=(self.process, self.commands), daemon=True).start()

    def read_output(self, process):
        try:
            with process.stdout:
                for line in process.stdout:
                    self.lines.append(line.rstrip("\r\n")[:4000])
        except OSError:
            pass

    def write_commands(self, process, commands):
        try:
            with process.stdin:
                while process.poll() is None:
                    command = commands.get()
                    if command is None:
                        return
                    process.stdin.write(command + "\n")
                    process.stdin.flush()
        except (OSError, ValueError):
            pass

    def send(self, command):
        command = command.strip().removeprefix("/")
        if not self.can_manage or not command or len(command) > 1024 or any(ord(c) < 32 for c in command):
            return False
        try:
            self.commands.put_nowait(command)
        except Full:
            return False
        if command == "stop":
            self.stopping = True
        return True

    def send_entry(self):
        if self.send(self.entry.get()):
            self.entry.delete(0, "end")

    def stop(self):
        if self.can_manage and messagebox.askyesno(
            self.tr("Stop server?", "서버를 종료할까요?"),
            self.tr("Save the world and stop the server?", "월드를 저장한 뒤 서버를 종료할까요?"), parent=self.window
        ):
            self.send("stop")

    def close_app(self):
        if self.running:
            if not messagebox.askyesno(
                self.tr("Server is running", "서버 실행 중"),
                self.tr("Save and stop the server, then close?", "서버를 저장하고 종료한 뒤 앱을 닫을까요?"),
                parent=self.window if self.window and self.window.winfo_exists() else self.ui.root,
            ):
                return
            if self.stopping or self.send("stop"):
                self.close_when_stopped = True
        else:
            self.ui.root.destroy()

    def kick(self, name):
        if NAME.fullmatch(name):
            self.send(f"kick {name}")

    def ban(self, name):
        if not self.can_manage or not NAME.fullmatch(name):
            return
        if messagebox.askyesno(self.tr("Confirm ban", "밴 확인"),
                               self.tr("Really ban {name}?", "{name} 님을 정말 밴하시겠습니까?").format(name=name),
                               icon="warning", default="no", parent=self.ui.root):
            self.send(f"ban {name}")

    def unban(self):
        selection = self.ban_list.curselection()
        if selection and selection[0] < len(self.bans):
            name = self.bans[selection[0]][0]
            self.send(f"pardon {name}")

    def refresh_bans(self, force=False):
        if self.window is None or not self.window.winfo_exists():
            return
        rows = ban_rows(self.directory / "banned-players.json")
        if force or rows != self.bans:
            self.bans = rows
            self.ban_list.delete(0, "end")
            for name, reason in rows:
                self.ban_list.insert("end", f"{name} — {reason}" if reason else name)

    def poll(self):
        running = self.running
        if self.last_running != running:
            self.last_running = running
            self.ui.redraw()
        incoming = []
        for _ in range(200):
            try:
                line = self.lines.popleft()
            except IndexError:
                break
            incoming.append(line)
            roster = PLAYERS.search(line)
            if roster:
                self.player_list = [name for part in roster[1].split(",")
                                    if NAME.fullmatch(name := part.strip())]
        self.console_history.extend(incoming)
        self.show_lines(incoming)
        if self.close_when_stopped and not self.running:
            self.ui.root.destroy()
            return
        if self.can_manage:
            self.roster_ticks += 1
            if self.roster_ticks % 17 == 0:
                self.send("list")
        elif self.process is not None and self.process.poll() is not None:
            self.player_list = None
            if self.commands:
                try:
                    self.commands.put_nowait(None)
                except Full:
                    pass
                self.commands = None
        if self.window and self.window.winfo_exists():
            ready = "normal" if self.can_manage else "disabled"
            self.start_button.configure(state="disabled" if self.running else "normal")
            self.stop_button.configure(state=ready)
            self.send_button.configure(state=ready)
            self.entry.configure(state=ready)
            self.unban_button.configure(state=ready)
            self.state.set(self.tr("Stopping…", "종료 중…") if self.running and self.stopping else
                           self.tr("Running here", "이 앱에서 실행 중") if self.running else
                           self.tr("Server not started here", "이 앱에서 시작한 서버 없음"))
            self.refresh_bans()
        self.ui.root.after(300, self.poll)
