from pathlib import Path
import json
import re
import socket
import struct
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

AFK_SECONDS = 300
POLL_MS = 5000
TIMEOUT = 2.0


def receive(sock, size):
    if not 0 <= size <= 2_097_152:
        raise ValueError("Invalid response size")
    result = bytearray()
    while len(result) < size:
        part = sock.recv(size - len(result))
        if not part:
            raise EOFError("Connection closed")
        result.extend(part)
    return bytes(result)


def varint(number):
    result = bytearray()
    number &= 0xffffffff
    while number >= 128:
        result.append((number & 127) | 128)
        number >>= 7
    result.append(number)
    return bytes(result)


def read_varint(read):
    result = 0
    for shift in range(0, 35, 7):
        byte = read(1)[0]
        result |= (byte & 127) << shift
        if byte < 128:
            return result
    raise ValueError("Invalid VarInt")


def query_status(host, port):
    address = host.encode("utf-8")
    handshake = b"\x00" + varint(-1) + varint(len(address)) + address + struct.pack(">H", port) + b"\x01"
    with socket.create_connection((host, port), TIMEOUT) as sock:
        sock.sendall(varint(len(handshake)) + handshake + b"\x01\x00")
        read = lambda size: receive(sock, size)
        packet = receive(sock, read_varint(read))
    from io import BytesIO
    stream = BytesIO(packet)
    if read_varint(stream.read) != 0:
        raise ValueError("Invalid status packet")
    players = json.loads(stream.read(read_varint(stream.read)))["players"]
    if not isinstance(players, dict) or not all(type(players.get(key)) is int for key in ("online", "max")):
        raise ValueError("Invalid player status")
    sample = players.get("sample")
    players["sample"] = sample[:1000] if isinstance(sample, list) else []
    return players


class Rcon:
    def __init__(self, sock):
        self.sock = sock
        self.request_id = 0

    def exchange(self, kind, value):
        self.request_id += 1
        body = struct.pack("<ii", self.request_id, kind) + value.encode("utf-8") + b"\0\0"
        self.sock.sendall(struct.pack("<i", len(body)) + body)
        for _ in range(8):
            length, = struct.unpack("<i", receive(self.sock, 4))
            packet = receive(self.sock, length)
            if len(packet) < 10:
                raise ValueError("Invalid RCON packet")
            response_id, response_kind = struct.unpack_from("<ii", packet)
            if response_id == -1:
                raise ValueError("RCON authentication failed")
            if response_id == self.request_id and (kind != 3 or response_kind == 2):
                return packet[8:-2].decode("utf-8", "replace")
        raise ValueError("Unexpected RCON packets")


def numbers(reply, count):
    match = re.search(r"\[([^\[\]]+)\]\s*$", reply)
    if match:
        parts = match[1].split(",")
        if len(parts) == count:
            try:
                return tuple(round(float(part.strip().rstrip("dDfF")), 3) for part in parts)
            except ValueError:
                pass
    return None


def query_rcon(port, password):
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as sock:
        rcon = Rcon(sock)
        rcon.exchange(3, password)
        summary = rcon.exchange(2, "list")
        match = re.search(r"There are (\d+) of a max of (\d+) players online:(.*)", summary, re.S)
        if not match:
            raise ValueError("Unsupported list response")
        online, maximum = map(int, match.groups()[:2])
        names = [name.strip() for name in match[3].split(",") if name.strip()]
        players = {}
        for name in names:
            if not re.fullmatch(r"[A-Za-z0-9_]{1,16}", name):
                continue
            position = numbers(rcon.exchange(2, f"data get entity {name} Pos"), 3)
            rotation = numbers(rcon.exchange(2, f"data get entity {name} Rotation"), 2)
            players[name] = position + rotation if position is not None and rotation is not None else None
        return online, maximum, players


CHAT = re.compile(r"\]:\s*(?:\[Not Secure\]\s*)?<[A-Za-z0-9_]{1,16}>\s*.*$")


def latest_chat(path):
    with Path(path).open("rb") as log:
        size = log.seek(0, 2)
        log.seek(max(0, size - 262_144))
        if size > 262_144:
            log.readline()
        lines = log.read(262_144).decode("utf-8", "replace").splitlines()
    return [match.group(0).split("]:", 1)[1].strip()
            for line in lines if (match := CHAT.search(line))][-2:]


def local_server(directory):
    properties = directory / "server.properties"
    if not properties.is_file():
        return None
    settings = {}
    for line in properties.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if not line.lstrip().startswith(("#", "!")) and "=" in line:
            key, value = line.split("=", 1)
            key = key.strip()
            if key in ("server-ip", "server-port", "rcon.port"):
                settings[key] = value.strip()
    return settings


def rounded(canvas, x1, y1, x2, y2, radius, color):
    points = (x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
              x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
              x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1)
    return canvas.create_polygon(points, smooth=True, splinesteps=24, fill=color, outline="")


LANGUAGES = ("English", "한국어", "日本語", "简体中文")
TEXT = {
    'title': ('Minecraft Server Monitor', '마크 서버 모니터', 'マイクラサーバーモニター', 'Minecraft 服务器监视器'),
    'ready': ('Server monitor', '서버 연결', 'サーバーモニター', '服务器监视器'),
    'enter': ('Enter a server address in settings.', '설정에서 서버 주소를 입력하세요.', '設定でサーバーアドレスを入力してください。', '请在设置中输入服务器地址。'),
    'settings': ('Settings', '설정', '設定', '设置'),
    'player': ('Player', '플레이어', 'プレイヤー', '玩家'),
    'state': ('Status', '상태', '状態', '状态'),
    'chat': ('Recent chat', '최근 채팅', '最近のチャット', '最近聊天'),
    'host': ('Server address', '서버 주소', 'サーバーアドレス', '服务器地址'),
    'port': ('Game port', '게임 포트', 'ゲームポート', '游戏端口'),
    'rcon_port': ('Local RCON port', '로컬 RCON 포트', 'ローカル RCON ポート', '本地 RCON 端口'),
    'password': ('RCON password', 'RCON 비밀번호', 'RCON パスワード', 'RCON 密码'),
    'log': ('Choose chat log', '채팅 로그 선택', 'チャットログを選択', '选择聊天日志'),
    'connect': ('Connect', '연결', '接続', '连接'),
    'language': ('Language', '언어', '言語', '语言'),
    'log_hint': ('Choose a chat log in settings.', '설정에서 채팅 로그를 선택하세요.', '設定でチャットログを選択してください。', '请在设置中选择聊天日志。'),
    'log_error': ('Could not read the log.', '로그를 읽을 수 없어요.', 'ログを読み込めません。', '无法读取日志。'),
    'empty_chat': ('No chat yet.', '아직 채팅이 없어요.', 'チャットはまだありません。', '暂时没有聊天。'),
    'invalid': ('Check the server address and ports.', '서버 주소와 포트 번호를 확인하세요.', 'サーバーアドレスとポートを確認してください。', '请检查服务器地址和端口。'),
    'connecting': ('Connecting…', '연결 중…', '接続中…', '正在连接…'),
    'rcon_error': ('Local RCON failed. Check port and password.', '로컬 RCON 연결 실패. 포트와 비밀번호를 확인하세요.', 'ローカル RCON 接続失敗。ポートとパスワードを確認してください。', '本地 RCON 连接失败。请检查端口和密码。'),
    'unknown': ('AFK unknown', 'AFK 확인 불가', '離席不明', '挂机状态未知'),
    'afk': ('Away', '자리 비움', '離席中', '挂机中'),
    'active': ('Active', '활동 중', '活動中', '活跃'),
    'online': ('Online {n} / {max}', '접속 중 {n} / {max}', '接続中 {n} / {max}', '在线 {n} / {max}'),
    'afk_rule': ('Away after 5 min without movement or camera changes.', '이동·시점 변화가 5분간 없으면 자리 비움', '移動や視点の変化が 5 分なければ離席', '5 分钟内位置和视角无变化时标记挂机'),
    'public': ('Public names only · AFK needs local RCON', '공개된 이름만 표시 · AFK는 로컬 RCON 필요', '公開名のみ · 離席表示にはローカル RCON が必要', '仅显示公开名称 · 挂机检测需要本地 RCON'),
    'offline': ('No server response', '서버 응답 없음', 'サーバー応答なし', '服务器无响应'),
    'offline_hint': ('Check the server address and game port.', '서버 주소와 게임 포트를 확인하세요.', 'サーバーアドレスとゲームポートを確認してください。', '请检查服务器地址和游戏端口。'),
}


class Monitor:
    def __init__(self, root):
        self.root = root
        self.language_index = 0
        self.root.title(self.tr("title"))
        self.root.geometry("402x236")
        self.root.minsize(356, 222)
        bg, panel, text, muted, accent = "#edf8ff", "#fbfdff", "#214663", "#456a83", "#207458"
        self.root.configure(background=bg)
        self.chat_path = None
        self.chat_lines = tk.StringVar()
        self.history = {}
        self.generation = 0
        self.host = tk.StringVar(value="localhost")
        self.port = tk.StringVar(value="25565")
        self.rcon_port = tk.StringVar(value="25575")
        self.password = tk.StringVar()
        self.status = tk.StringVar(value=self.tr("ready"))
        self.detail = tk.StringVar(value=self.tr("enter"))
        self.settings_window = None
        self.status_message = ("ready", {})
        self.detail_message = ("enter", {})
        self.rows = []

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Monitor.Treeview", background=panel, fieldbackground=panel,
                        foreground=text, borderwidth=0, rowheight=23, font=("Malgun Gothic", 9))
        style.configure("Monitor.Treeview.Heading", background=panel, foreground=muted,
                        borderwidth=0, font=("Malgun Gothic", 9, "bold"))
        style.map("Monitor.Treeview", background=[("selected", "#d1ebff")], foreground=[("selected", text)])
        style.configure("Monitor.Vertical.TScrollbar", background="#a9cde5",
                        troughcolor=panel, bordercolor=panel, arrowcolor=muted)

        frame = tk.Frame(root, bg=bg, padx=12, pady=9)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        header = tk.Canvas(frame, bg=bg, height=62, highlightthickness=0)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        cloud_bg = "#d4efff"
        status = tk.Label(header, textvariable=self.status, bg=cloud_bg, fg=text,
                          font=("Malgun Gothic", 12, "bold"), padx=0)
        detail = tk.Label(header, textvariable=self.detail, bg=cloud_bg, fg=muted,
                          anchor="w", font=("Malgun Gothic", 8), padx=0)
        self.settings_button = tk.Button(header, text=self.tr("settings"), command=self.open_settings,
                             bg="#f7fcff", fg=text, activebackground="#bde4ff",
                             activeforeground=text, relief="flat", bd=0,
                             cursor="hand2", font=("Malgun Gothic", 9), padx=11, pady=3)
        status_item = header.create_window(56, 20, anchor="w", window=status)
        detail_item = header.create_window(56, 42, anchor="w", window=detail)
        settings_item = header.create_window(0, 20, anchor="e", window=self.settings_button)

        def draw_header(event):
            header.delete("decoration")
            card = rounded(header, 0, 0, event.width, 61, 15, cloud_bg)
            header.addtag_withtag("decoration", card)
            header.tag_lower(card)
            for bounds in ((14, 22, 44, 39), (18, 16, 34, 35), (28, 19, 41, 36)):
                header.create_oval(*bounds, fill="#ffffff", outline="", tags="decoration")
            for x in (23, 33):
                header.create_oval(x, 28, x + 3, 32, fill="#284e6a", outline="", tags="decoration")
            header.create_arc(26, 31, 32, 36, start=190, extent=160, style="arc",
                              outline="#284e6a", tags="decoration")
            for x in (19, 37):
                header.create_oval(x, 32, x + 4, 34, fill="#faa9ba", outline="", tags="decoration")
            header.coords(settings_item, event.width - 9, 20)
            header.itemconfigure(detail_item, width=max(180, event.width - 68))
            header.tag_raise(status_item)
            header.tag_raise(detail_item)
            header.tag_raise(settings_item)

        header.bind("<Configure>", draw_header)

        body = tk.Frame(frame, bg=panel)
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(body, columns=("name", "state"), show="headings", height=3,
                                  style="Monitor.Treeview")
        self.table.heading("name", text=self.tr("player"), anchor="w")
        self.table.heading("state", text=self.tr("state"), anchor="w")
        self.table.column("name", minwidth=120, width=220)
        self.table.column("state", minwidth=105, width=128, stretch=False)
        self.table.tag_configure("afk", foreground="#95621e")
        self.table.tag_configure("active", foreground=accent)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.table.yview,
                               style="Monitor.Vertical.TScrollbar")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        self.chat_heading = tk.Label(frame, text=self.tr("chat"), bg=bg, fg=muted, anchor="w",
                 font=("Malgun Gothic", 8, "bold"))
        self.chat_heading.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        tk.Label(frame, textvariable=self.chat_lines, bg=panel, fg=text, anchor="nw",
                 justify="left", height=2, width=1, padx=6, pady=2,
                 font=("Malgun Gothic", 8)).grid(row=4, column=0, sticky="ew")

        directory = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
        try:
            settings = local_server(directory)
        except OSError:
            settings = None
        if settings is not None:
            self.host.set(settings.get("server-ip") or "localhost")
            self.port.set(settings.get("server-port") or "25565")
            self.rcon_port.set(settings.get("rcon.port") or "25575")
            self.chat_path = directory / "logs" / "latest.log"
            self.root.after(0, self.connect)
        self.refresh_chat()

    def open_settings(self):
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        window = tk.Toplevel(self.root)
        self.settings_window = window
        window.title(self.tr("settings"))
        window.resizable(False, False)
        window.transient(self.root)
        frame = ttk.Frame(window, padding=12)
        frame.pack()
        for row, label, value, show in (
            (0, self.tr("host"), self.host, ""),
            (1, self.tr("port"), self.port, ""),
            (2, self.tr("rcon_port"), self.rcon_port, ""),
            (3, self.tr("password"), self.password, "*"),
        ):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(frame, textvariable=value, show=show).grid(row=row, column=1, padx=(8, 0))
        ttk.Label(frame, text=self.tr("language")).grid(row=4, column=0, sticky="w", pady=3)
        languages = ttk.Combobox(frame, values=LANGUAGES, state="readonly", width=17)
        languages.current(self.language_index)
        languages.grid(row=4, column=1, padx=(8, 0), sticky="ew")
        languages.bind("<<ComboboxSelected>>", lambda _: self.change_language(languages.current()))
        ttk.Button(frame, text=self.tr("log"), command=self.select_chat_log).grid(row=5, column=0, pady=(8, 0))
        ttk.Button(frame, text=self.tr("connect"), command=lambda: (self.connect(), window.destroy())).grid(
            row=5, column=1, sticky="e", pady=(8, 0))

    def select_chat_log(self):
        chosen = filedialog.askopenfilename(
            title=self.tr("log"),
            filetypes=[("Minecraft log", "*.log"), ("All files", "*.*")],
        )
        if chosen:
            self.chat_path = chosen
            self.show_chat()

    def show_chat(self):
        if self.chat_path is None:
            self.chat_lines.set(self.tr("log_hint") + "\n")
            return
        try:
            lines = latest_chat(self.chat_path)
        except OSError:
            self.chat_lines.set(self.tr("log_error") + "\n")
            return
        if not lines:
            lines = [self.tr("empty_chat")]
        self.chat_lines.set("\n".join(line[:100] for line in lines + [""] * (2 - len(lines))))

    def refresh_chat(self):
        self.show_chat()
        self.root.after(1500, self.refresh_chat)


    def connect(self):
        self.generation += 1
        self.history.clear()
        self.render([])
        try:
            host = self.host.get().strip()
            port = int(self.port.get())
            password = self.password.get()
            rcon_port = int(self.rcon_port.get()) if password else 25575
            if not host or any(not 1 <= p <= 65535 for p in (port, rcon_port)):
                raise ValueError
        except ValueError:
            self.message("status", "invalid")
            return
        self.message("status", "connecting")
        self.poll(self.generation, (host, port, rcon_port, password))

    def poll(self, generation, config):
        if generation != self.generation:
            return
        def worker():
            host, port, rcon_port, password = config
            result = None
            error = ""
            if password:
                try:
                    result = query_rcon(rcon_port, password)
                except (OSError, EOFError, ValueError, struct.error):
                    error = "rcon_error"
            status = None
            if result is None:
                try:
                    status = query_status(host, port)
                except (OSError, EOFError, ValueError, IndexError, KeyError):
                    pass
            self.root.after(0, self.update, generation, config, result, status, error)
        threading.Thread(target=worker, daemon=True).start()

    def update(self, generation, config, result, status, error):
        if generation != self.generation:
            return
        rows = []
        if result is not None:
            online, maximum, players = result
            now = time.monotonic()
            new_history = {}
            for name, activity in sorted(players.items(), key=lambda entry: entry[0].casefold()):
                if activity is None:
                    rows.append((name, "unknown", ""))
                    continue
                previous, since = self.history.get(name, (None, now))
                if activity != previous:
                    since = now
                new_history[name] = activity, since
                afk = now - since >= AFK_SECONDS
                rows.append((name, "afk" if afk else "active", "afk" if afk else "active"))
            self.history = new_history
            self.message("status", "online", n=online, max=maximum)
            self.message("detail", "afk_rule")
        elif status is not None:
            self.history.clear()
            self.message("status", "online", n=status["online"], max=status["max"])
            for player in status.get("sample", []):
                if isinstance(player, dict) and isinstance(player.get("name"), str) and re.fullmatch(r"[A-Za-z0-9_]{1,16}", player["name"]):
                    rows.append((player["name"], "unknown", ""))
            self.message("detail", error or "public")
        else:
            self.history.clear()
            self.message("status", "offline")
            self.message("detail", error or "offline_hint")
        self.render(rows)
        self.root.after(POLL_MS, self.poll, generation, config)

    def tr(self, key, **values):
        return TEXT[key][self.language_index].format(**values)

    def message(self, target, key, **values):
        setattr(self, target + "_message", (key, values))
        getattr(self, target).set(self.tr(key, **values))

    def change_language(self, index):
        self.language_index = index
        self.root.title(self.tr("title"))
        self.settings_button.configure(text=self.tr("settings"))
        self.chat_heading.configure(text=self.tr("chat"))
        self.table.heading("name", text=self.tr("player"))
        self.table.heading("state", text=self.tr("state"))
        for target in ("status", "detail"):
            key, values = getattr(self, target + "_message")
            self.message(target, key, **values)
        self.render(self.rows)
        self.show_chat()
        self.settings_window.destroy()
        self.open_settings()

    def render(self, rows):
        self.rows = rows
        if self.table.get_children():
            self.table.delete(*self.table.get_children())
        for name, state, tag in rows:
            self.table.insert("", "end", values=(name, self.tr(state)), tags=(tag,))


if __name__ == "__main__":
    window = tk.Tk()
    Monitor(window)
    window.mainloop()
