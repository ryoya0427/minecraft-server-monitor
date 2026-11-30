from pathlib import Path
import json
import base64
import http.client
import hashlib
import re
import socket
import struct
import sys
import threading
import time
import uuid
from urllib.parse import urlsplit
import tkinter as tk
from tkinter import filedialog, font, ttk
from server_console import ServerConsole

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


def public_https(host, path, maximum):
    connection = http.client.HTTPSConnection(host, timeout=3)
    try:
        connection.request("GET", path, headers={"User-Agent": "Minecraft-Server-Monitor"})
        response = connection.getresponse()
        if response.status != 200:
            return b""
        data = response.read(maximum + 1)
        return data if len(data) <= maximum else b""
    finally:
        connection.close()


def minecraft_skin(name, account_id):
    if not PLAYER_NAME.fullmatch(name):
        return b""
    if not account_id:
        profile = json.loads(public_https("api.minecraftservices.com",
                             f"/minecraft/profile/lookup/name/{name}", 16_384))
        account_id = profile.get("id", "")
    if not isinstance(account_id, str):
        return b""
    account_id = account_id.replace("-", "").lower()
    if not re.fullmatch(r"[0-9a-f]{32}", account_id):
        return b""
    profile = json.loads(public_https("sessionserver.mojang.com",
                         f"/session/minecraft/profile/{account_id}", 32_768))
    for item in profile.get("properties", []):
        if item.get("name") != "textures":
            continue
        textures = json.loads(base64.b64decode(item["value"], validate=True))
        url = urlsplit(textures.get("textures", {}).get("SKIN", {}).get("url", ""))
        if url.scheme not in ("http", "https") or url.netloc != "textures.minecraft.net":
            return b""
        if not re.fullmatch(r"/texture/[0-9a-f]{32,64}", url.path) or url.query or url.fragment:
            return b""
        return public_https("textures.minecraft.net", url.path, 262_144)
    return b""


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


CHAT = re.compile(r"\]:\s*(?:(?:\[Not Secure\]\s*)?<[A-Za-z0-9_]{1,16}>|\[Admin\])\s*.*$")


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

TEXT.update({
    'public_chat': ('Server chat', '서버 공개 채팅', 'サーバー公開チャット', '服务器公开聊天'),
    'open_chat': ('Send chat', '채팅 보내기', 'チャット送信', '发送聊天'),
    'admin_chat': ('Admin chat', '관리자 대화', '管理者チャット', '管理员对话'),
    'request': ('Private request from {name}', '{name}님의 1:1 대화 요청', '{name} さんからの個別チャット', '来自 {name} 的私聊'),
    'block': ('Block', '차단', 'ブロック', '屏蔽'),
    'blocked': ('Blocked players', '차단 목록', 'ブロック一覧', '屏蔽列表'),
    'unblock': ('Unblock', '차단 해제', 'ブロック解除', '取消屏蔽'),
    'send': ('Send', '보내기', '送信', '发送'),
    'sent': ('Delivered', '전달됨', '送信済み', '已送达'),
    'not_sent': ('Player offline or not found', '플레이어가 오프라인이거나 찾을 수 없어요', 'プレイヤーが見つかりません', '玩家离线或不存在'),
    'pending': ('Sending…', '보내는 중…', '送信中…', '正在发送…'),
    'timed_out': ('Delivery could not be confirmed', '전달 여부를 확인할 수 없어요', '配信を確認できません', '无法确认送达'),
    'busy': ('Wait for the previous message', '이전 답장이 전달될 때까지 기다려 주세요', '前の送信が終わるまでお待ちください', '请等待上一条消息发送'),
    'bridge_wait': ('Admin chat: reload server scripts', '관리자 대화: 서버 스크립트 다시 불러오기', '管理者チャット: サーバースクリプトを再読込', '管理员对话：请重新加载服务器脚本'),
    'bridge_error': ('Admin chat: folder unavailable', '관리자 대화: 서버 폴더에 쓸 수 없어요', '管理者チャット: フォルダーを使用できません', '管理员对话：无法写入服务器文件夹'),
})
TEXT.update({
    'whisper': ('Whisper to {name}', '{name}에게 귓속말', '{name} にささやく', '私聊 {name}'),
    'help': ('Help', '도움말', 'ヘルプ', '帮助'),
    'help_widget': ('− / + Collapse or expand · × close. Drag the blue header to move.', '− / +로 접거나 펼치고, ×로 닫아요. 파란 상단을 드래그하면 이동해요.', '− / + で折り畳み・展開、× で閉じます。青いヘッダーで移動できます。', '− / + 折叠或展开，× 关闭。拖动蓝色标题区移动。'),
    'help_send': ('Type below Recent chat. Send or Enter broadcasts as [Admin].', '최근 채팅 아래에 입력하고 보내기 또는 Enter를 누르면 [Admin] 공개 채팅을 보내요.', '最近のチャットの下で入力し、送信か Enter で [Admin] として全体に送ります。', '在最近聊天下输入，点击发送或按 Enter，以 [Admin] 名义公开发送。'),
    'help_whisper': ('Click a player name to whisper. Only that player receives it.', '접속자 이름을 클릭하면 그 사람에게만 귓속말을 보낼 수 있어요.', 'プレイヤー名をクリックすると、その相手だけにメッセージを送れます。', '点击玩家名称即可私聊，只有该玩家会收到。'),
    'help_block': ('Block stops an account’s requests. Unblock in Settings → Blocked players.', '차단하면 그 계정의 호출을 막아요. 설정 → 차단 목록에서 해제할 수 있어요.', 'ブロックで相手の呼び出しを止め、「設定 → ブロック一覧」で解除できます。', '屏蔽后不再接收该账号的呼叫，可在设置 → 屏蔽列表中解除。'),
    'help_setup': ('Settings connects to the server and selects a chat log. Local RCON adds full names and AFK. Sending requires the local KubeJS bridge.', '설정에서 서버에 연결하고 로그를 선택해요. 로컬 RCON을 연결하면 전체 접속자와 AFK를 볼 수 있어요. 채팅 전송은 KubeJS 연동이 필요해요.', '設定でサーバー接続とログを選択します。ローカル RCON で全員の名前と離席を表示できます。送信には KubeJS 連携が必要です。', '在设置中连接服务器并选择日志。本地 RCON 可显示全部玩家和挂机状态。发送聊天需要本地 KubeJS 桥接。'),
})
TEXT.update({
    "console": ("Console", "콘솔", "コンソール", "控制台"),
    "start_server": ("Start server", "서버 시작", "サーバー起動", "启动服务器"),
    "whisper_action": ("Whisper", "귓속말", "ささやく", "私聊"),
    "kick_action": ("Kick", "킥", "キック", "踢出"),
    "ban_action": ("Ban", "밴", "BAN", "封禁"),
    "help_console": ("Start the server from this app. Then right-click a player to kick or ban them.",
                     "이 앱에서 서버를 시작한 뒤 이름을 우클릭하면 킥과 밴을 사용할 수 있어요.",
                     "このアプリからサーバーを起動し、名前を右クリックしてキックや BAN を選びます。",
                     "从此应用启动服务器后，右键点击玩家名称即可踢出或封禁。"),
})

PLAYER_NAME = re.compile(r"[A-Za-z0-9_]{1,16}")
PLAYER_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def sequence_number(value):
    # KubeJS/Rhino may serialize integral JavaScript numbers as JSON doubles.
    if type(value) is int and 0 < value <= 2**53:
        return value
    if type(value) is float and 0 < value <= 2**53 and value.is_integer():
        return int(value)
    return 0


def read_local_json(path):
    try:
        with path.open("rb") as source:
            return json.loads(source.read(131_073)) if path.stat().st_size <= 131_072 else None
    except (OSError, ValueError):
        return None


def write_local_json(path, data):
    pending = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        pending.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def install_chat_bridge(server):
    scripts = server / "kubejs" / "server_scripts"
    if not scripts.is_dir() and not any((server / "mods").glob("kubejs-*.jar")):
        return None
    scripts.mkdir(parents=True, exist_ok=True)
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "minecraft-server-monitor-admin-chat.js"
    script = scripts / bundled.name
    data = bundled.read_bytes()
    if script.exists():
        if script.read_bytes() != data:
            raise OSError("The existing chat bridge was left unchanged")
        return scripts.parent

    # Migrate only a byte-for-byte copy of a previously released bridge.
    known_bridges = {
        "7c9e7143f8f02f98b7bdaf04b3d3d42d3d101fffe472c54e43dc5d217a196384",

                "e0e4629b28fad73f36df04331af96a460778d38032fc1f4b3b2afc38c3192ad0",
                "8ed6a8b36c4c7e24a6ee1976314a16e16eb8d62ea7cc6f0773aa4ab0bcc2fae9",
                "2118299fa69421073150f26542077bdd0829d85c84fa22e5daeb7d1722961fd8",
    }
    installed = []
    for candidate in scripts.glob("*-admin-chat.js"):
        previous = candidate.read_bytes()
        if b"private chat bridge" not in previous[:256]:
            continue
        if hashlib.sha256(previous).hexdigest() not in known_bridges:
            raise OSError("The existing chat bridge was left unchanged")
        installed.append(candidate)
    if len(installed) > 1:
        raise OSError("Multiple chat bridges were found")

    legacy = installed[0] if installed else None
    if legacy is not None:
        legacy_prefix = legacy.stem.removesuffix("-admin-chat")
        for old_suffix, new_suffix in (("blocked", "blocked"), ("monitor-cursor", "cursor")):
            old = scripts.parent / f"{legacy_prefix}-{old_suffix}.json"
            new = scripts.parent / f"minecraft-server-monitor-{new_suffix}.json"
            state = read_local_json(old)
            if isinstance(state, dict) and not new.exists():
                write_local_json(new, state)
        archived = legacy.with_suffix(".js.disabled")
        if archived.exists():
            raise OSError("A previous bridge backup already exists")
        legacy.rename(archived)
    try:
        with script.open("xb") as target:
            target.write(data)
    except OSError:
        if legacy is not None:
            archived.rename(legacy)
        raise
    return scripts.parent


class AdminChat:
    def __init__(self, ui, directory):
        self.ui = ui
        self.directory = directory
        self.session = None
        self.seen = 0
        self.started = False
        self.dialogs = {}
        self.history = {}
        self.pending = None
        self.identities = {}
        self.block_buttons = {}
        self.last_sound = 0
        self.cursor_path = directory / "minecraft-server-monitor-cursor.json"
        cursor = read_local_json(self.cursor_path)
        if isinstance(cursor, dict) and isinstance(cursor.get("session"), str):
            self.session = cursor["session"]
            self.seen = sequence_number(cursor.get("seq"))
        self.blocked_path = directory / "minecraft-server-monitor-blocked.json"
        blocked = read_local_json(self.blocked_path)
        self.blocked = blocked if isinstance(blocked, dict) else {}
        self.poll()

    def poll(self):
        data = read_local_json(self.directory / "minecraft-server-monitor-inbox.json")
        if isinstance(data, dict) and isinstance(data.get("session"), str):
            messages = data.get("messages")
            if not isinstance(messages, list):
                messages = []
            previous = self.session, self.seen
            if data["session"] != self.session:
                self.session = data["session"]
                self.seen = 0
            self.started = True
            for item in messages:
                if not isinstance(item, dict):
                    continue
                seq = sequence_number(item.get("seq"))
                if seq <= self.seen:
                    continue
                self.seen = seq
                name, player_id, body = (item.get(k) for k in ("player", "uuid", "body"))
                if not all(isinstance(x, str) for x in (name, player_id, body)):
                    continue
                if not PLAYER_NAME.fullmatch(name) or not PLAYER_UUID.fullmatch(player_id) or player_id in self.blocked:
                    continue
                key = name.casefold()
                self.identities[key] = player_id
                self.add_line(key, name, body[:256])
                self.open(key, name)
                self.update_block_button(key)
                if time.monotonic() - self.last_sound > 2:
                    self.last_sound = time.monotonic()
                    try:
                        import winsound
                        winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
                    except (ImportError, RuntimeError):
                        self.ui.root.bell()
            if previous != (self.session, self.seen):
                try:
                    write_local_json(self.cursor_path, {"session": self.session, "seq": self.seen})
                except OSError:
                    pass
            ack = data.get("ack")
        else:
            ack = None
        if self.pending is not None:
            request_id, player_id, deadline, body = self.pending
            if isinstance(ack, dict) and ack.get("id") == request_id:
                delivered = ack.get("delivered") is True
                if delivered and player_id is not None:
                    identity = ack.get("uuid")
                    if isinstance(identity, str) and PLAYER_UUID.fullmatch(identity):
                        self.identities[player_id] = identity
                        self.update_block_button(player_id)
                    self.add_line(player_id, "Admin", body)
                self.set_status(player_id, "sent" if delivered else "not_sent")
                self.pending = None
            elif time.monotonic() > deadline:
                self.set_status(player_id, "timed_out")
                self.pending = None
        self.ui.root.after(900, self.poll)

    def add_line(self, player_id, name, body):
        lines = self.history.setdefault(player_id, [])
        lines.append((name, body))
        del lines[:-50]
        self.refresh_history(player_id)

    def refresh_history(self, player_id):
        dialog = self.dialogs.get(player_id)
        if not dialog or not dialog[0].winfo_exists():
            return
        output = dialog[1]
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("end", "\n".join(f"{name}: {body}" for name, body in self.history.get(player_id, ())))
        output.see("end")
        output.configure(state="disabled")

    def set_status(self, player_id, key):
        if player_id is None:
            self.ui.public_status.set(self.ui.tr(key))
            return
        dialog = self.dialogs.get(player_id)
        if dialog and dialog[0].winfo_exists():
            dialog[2].set(self.ui.tr(key))

    def open_direct(self, name):
        if PLAYER_NAME.fullmatch(name):
            self.open(name.casefold(), name, direct=True)

    def update_block_button(self, key):
        button = self.block_buttons.get(key)
        if button is not None and button.winfo_exists():
            button.configure(state="normal" if key in self.identities else "disabled")

    def open(self, player_id, name, direct=False):
        existing = self.dialogs.get(player_id)
        if existing and existing[0].winfo_exists():
            if direct:
                existing[0].lift()
            return
        self.dialogs = {key: value for key, value in self.dialogs.items() if value[0].winfo_exists()}
        if len(self.dialogs) >= 6:
            return
        window = tk.Toplevel(self.ui.root)
        window.title(self.ui.tr("whisper" if direct else "request", name=name))
        window.attributes("-topmost", True)
        window.geometry(f"355x225+{max(8, self.ui.root.winfo_x()-40)}+{self.ui.root.winfo_y()+65}")
        window.configure(bg="#eaf8ff")
        frame = ttk.Frame(window, padding=8)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        output = tk.Text(frame, height=5, wrap="word", state="disabled", bg="#f9fdff",
                         fg="#244760", relief="flat", font=("Malgun Gothic", 9))
        output.grid(row=0, column=0, columnspan=3, sticky="nsew", pady=(0, 5))
        status = tk.StringVar()
        self.dialogs[player_id] = (window, output, status)
        entry = ttk.Entry(frame)
        entry.grid(row=1, column=0, sticky="ew")
        send = lambda: self.send(player_id, name, entry)
        entry.bind("<Return>", lambda _: send())
        ttk.Button(frame, text=self.ui.tr("send"), command=send).grid(row=1, column=1, padx=3)
        button = ttk.Button(frame, text=self.ui.tr("block"),
                            command=lambda: self.block(self.identities[player_id], name, window))
        button.grid(row=1, column=2)
        self.block_buttons[player_id] = button
        self.update_block_button(player_id)
        ttk.Label(frame, textvariable=status).grid(row=2, column=0, columnspan=3, sticky="w")
        self.refresh_history(player_id)

    def send(self, player_id, name, entry):
        if self.pending is not None:
            self.set_status(player_id, "busy")
            return
        body = entry.get().strip()[:256]
        identity = self.identities.get(player_id)
        if not body or identity in self.blocked:
            return
        if self.session is None:
            self.set_status(player_id, "bridge_wait")
            return
        request_id = uuid.uuid4().hex
        try:
            write_local_json(self.directory / "minecraft-server-monitor-outbox.json",
                             {"session": self.session, "id": request_id,
                              "kind": "public" if player_id is None else ("private" if identity else "direct"),
                              "player": name, "uuid": identity, "body": body})
        except OSError:
            self.set_status(player_id, "bridge_error")
            return
        self.pending = (request_id, player_id, time.monotonic() + 15, body)
        self.set_status(player_id, "pending")
        entry.delete(0, "end")

    def block(self, player_id, name, window):
        updated = dict(self.blocked, **{player_id: name})
        try:
            write_local_json(self.blocked_path, updated)
        except OSError:
            self.set_status(player_id, "bridge_error")
            return
        self.blocked = updated
        window.destroy()

    def manage_blocks(self):
        window = tk.Toplevel(self.ui.root)
        window.title(self.ui.tr("blocked"))
        window.attributes("-topmost", True)
        listing = tk.Listbox(window, height=6, exportselection=False)
        listing.pack(fill="both", expand=True, padx=8, pady=8)
        players = list(self.blocked.items())
        for _, name in players:
            listing.insert("end", name)
        def unblock():
            selection = listing.curselection()
            if not selection:
                return
            updated = dict(self.blocked)
            updated.pop(players[selection[0]][0], None)
            try:
                write_local_json(self.blocked_path, updated)
            except OSError:
                self.ui.root.bell()
                return
            self.blocked = updated
            window.destroy()
        ttk.Button(window, text=self.ui.tr("unblock"), command=unblock).pack(pady=(0, 8))


class Monitor:
    def __init__(self, root):
        self.root = root
        self.language_index = 0
        self.root.title(self.tr("title"))
        self.expanded = True
        self.row_offset = 0
        self.drag_offset = None
        self.transparent = "#ff00fe"
        self.root.geometry(f"394x286+{max(8, root.winfo_screenwidth() - 426)}+56")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-transparentcolor", self.transparent)
        except tk.TclError:
            self.transparent = "#eaf8ff"
        self.root.configure(bg=self.transparent)
        self.chat_path = None
        self.admin_chat = None
        self.server_console = None
        self.local_endpoint = None
        self.monitoring_local = False
        self.bridge_problem = None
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
        self.player_ids = {}
        self.faces = {}
        self.avatar_inflight = set()
        self.default_face = self.make_default_face()
        self.poll_avatars_later = None

        self.canvas = tk.Canvas(root, bg=self.transparent, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self.public_status = tk.StringVar()
        self.public_entry = ttk.Entry(self.canvas, font=("Malgun Gothic", 9))
        self.public_send = ttk.Button(self.canvas, text=self.tr("send"), command=self.send_public)
        self.public_entry.bind("<Return>", lambda _: self.send_public())
        self.canvas.bind("<ButtonPress-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.stop_drag)
        self.canvas.bind("<MouseWheel>", self.scroll_players)
        self.root.bind("<Escape>", lambda _: self.toggle())
        self.root.bind("<Configure>", lambda _: self.redraw())
        for variable in (self.status, self.detail, self.chat_lines, self.public_status):
            variable.trace_add("write", lambda *_: self.redraw())
        self.redraw()

        directory = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
        try:
            settings = local_server(directory)
        except OSError:
            settings = None
        if settings is not None:
            self.server_console = ServerConsole(self, directory)
            self.host.set(settings.get("server-ip") or "localhost")
            self.port.set(settings.get("server-port") or "25565")
            self.rcon_port.set(settings.get("rcon.port") or "25575")
            self.local_endpoint = (self.host.get().casefold(), self.port.get())
            self.chat_path = directory / "logs" / "latest.log"
            try:
                bridge = install_chat_bridge(directory)
                if bridge is not None:
                    self.admin_chat = AdminChat(self, bridge)
            except OSError:
                self.bridge_problem = "bridge_error"
            self.root.after(0, self.connect)
        self.refresh_chat()

    def close_widget(self):
        if self.server_console:
            self.server_console.close_app()
        else:
            self.root.destroy()

    def player_menu(self, event, name):
        if not self.monitoring_local:
            return
        menu = tk.Menu(self.root, tearoff=False)
        console = self.server_console
        if self.admin_chat:
            menu.add_command(label=self.tr("whisper_action"),
                             command=lambda: self.admin_chat.open_direct(name))
        else:
            menu.add_command(label=self.tr("whisper_action"), state="disabled")
        if console and console.can_manage:
            menu.add_command(label=self.tr("kick_action"), command=lambda: console.kick(name))
            menu.add_command(label=self.tr("ban_action"), command=lambda: console.ban(name))
        else:
            menu.add_command(label=self.tr("kick_action"), state="disabled")
            menu.add_command(label=self.tr("ban_action"), state="disabled")
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def make_default_face(self):
        image = tk.PhotoImage(master=self.root, width=8, height=8)
        image.put("#a36e55", to=(0, 0, 8, 8))
        image.put("#d4a17b", to=(1, 2, 7, 7))
        image.put("#544438", to=(0, 0, 8, 2))
        image.put("#254d76", to=(2, 4, 3, 5))
        image.put("#254d76", to=(5, 4, 6, 5))
        image.put("#754636", to=(3, 6, 5, 7))
        return image.zoom(2, 2)

    def load_visible_avatars(self):
        self.poll_avatars_later = None
        if not self.expanded:
            return
        for name, _, _ in self.rows[self.row_offset:self.row_offset + 2]:
            key = (name.casefold(), self.player_ids.get(name.casefold()))
            if key in self.faces or key in self.avatar_inflight or len(self.avatar_inflight) >= 2:
                continue
            self.avatar_inflight.add(key)

            def worker(name=name, key=key):
                try:
                    raw = minecraft_skin(name, key[1])
                except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
                    raw = b""
                try:
                    self.root.after(0, self.finish_avatar, key, raw)
                except (RuntimeError, tk.TclError):
                    pass

            threading.Thread(target=worker, daemon=True).start()

    def finish_avatar(self, key, raw):
        self.avatar_inflight.discard(key)
        face = None
        if len(raw) >= 24 and raw[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
            width, height = struct.unpack_from(">II", raw, 16)
            if width in (64, 128, 256, 512) and height in (width, width // 2):
                try:
                    skin = tk.PhotoImage(master=self.root, data=base64.b64encode(raw).decode(), format="png")
                    step = width // 64
                    crop = tk.PhotoImage(master=self.root, width=8, height=8)
                    crop.tk.call(str(crop), "copy", str(skin), "-from", 8*step, 8*step, 16*step, 16*step,
                                 "-to", 0, 0, "-subsample", step, step)
                    crop.tk.call(str(crop), "copy", str(skin), "-from", 40*step, 8*step, 48*step, 16*step,
                                 "-to", 0, 0, "-subsample", step, step, "-compositingrule", "overlay")
                    face = crop.zoom(2, 2)
                except tk.TclError:
                    pass
        if len(self.faces) >= 256:
            self.faces.pop(next(iter(self.faces)))
        self.faces[key] = face
        self.redraw()

    def send_public(self):
        if self.monitoring_local and self.admin_chat is not None:
            self.admin_chat.send(None, None, self.public_entry)

    def start_drag(self, event):
        if event.y > 70 or event.x >= (277 if self.expanded else 225):
            return
        self.drag_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def drag(self, event):
        if self.drag_offset is None:
            return
        x = min(self.root.winfo_screenwidth() - 45, max(0, event.x_root - self.drag_offset[0]))
        y = min(self.root.winfo_screenheight() - 45, max(0, event.y_root - self.drag_offset[1]))
        self.root.geometry(f"+{x}+{y}")

    def stop_drag(self, _event):
        self.drag_offset = None

    def toggle(self):
        self.expanded = not self.expanded
        self.root.geometry("394x286" if self.expanded else "343x65")
        self.redraw()

    def scroll_players(self, event):
        if self.expanded and 76 <= event.y <= 156:
            self.row_offset = max(0, min(max(0, len(self.rows) - 2),
                                        self.row_offset + (-1 if event.delta > 0 else 1)))
            self.redraw()

    def redraw(self):
        c = self.canvas
        c.delete("all")
        w, h = (394, 286) if self.expanded else (343, 65)
        ink, muted = "#244760", "#456a83"
        rounded(c, 0, 0, w, h, 22, "#fbfeff")
        rounded(c, 2, 2, w - 2, h - 2, 20, "#eaf8ff")
        rounded(c, 8, 8, w - 8, 70 if self.expanded else 57, 15, "#d8f1ff")

        def label(x, y, value, size=9, color=ink, bold=False, max_width=None, anchor="w"):
            face = font.Font(root=self.root, family="Malgun Gothic", size=size,
                             weight="bold" if bold else "normal")
            if max_width is not None and face.measure(value) > max_width:
                value = value[:140]
                while value and face.measure(value + "…") > max_width:
                    value = value[:-1]
                value += "…"
            c.create_text(x, y, text=value, anchor=anchor, fill=color,
                          font=("Malgun Gothic", size, "bold" if bold else "normal"))

        rounded(c, 17, 15, 69, 62 if self.expanded else 51, 15, "#cceeff")
        shift = 0 if self.expanded else -4
        for x1, y1, x2, y2 in ((25, 36, 61, 52), (31, 27, 50, 48), (43, 32, 58, 48)):
            c.create_oval(x1, y1 + shift, x2, y2 + shift, fill="white", outline="")
        for x in (36, 47):
            c.create_oval(x, 39 + shift, x + 3, 43 + shift, fill=ink, outline="")
        for x in (30, 50):
            c.create_oval(x, 44 + shift, x + 6, 47 + shift, fill="#ffb1c3", outline="")
        c.create_arc(40, 39 + shift, 47, 46 + shift, start=180, extent=180, style="arc", outline=ink)

        ox = 280 if self.expanded else 230
        label(79, 29 if self.expanded else 32, self.status.get(), 12, bold=True, max_width=ox - 89)
        if self.expanded:
            dot = "#47b28a" if self.status_message[0] == "online" else "#87a8bc"
            c.create_oval(80, 55, 87, 62, fill=dot, outline="")
            label(93, 58, self.detail.get(), 8, muted, max_width=w - 112)
        for index, (glyph, action, color) in enumerate((
            ("−" if self.expanded else "+", self.toggle, muted),
            ("⚙", self.open_settings, muted),
            ("×", self.close_widget, "#a84c61"),
        )):
            x, y = ox + index * 34, 22 if self.expanded else 19
            tag = f"control{index}"
            box = rounded(c, x, y, x + 27, y + 27, 9, "#f7fcff")
            c.addtag_withtag(tag, box)
            c.create_text(x + 13.5, y + 13, text=glyph, fill=color,
                          font=("Segoe UI Symbol", 12), tags=tag)
            c.tag_bind(tag, "<ButtonRelease-1>", lambda _, action=action: action())
            c.tag_bind(tag, "<Enter>", lambda _, box=box: c.itemconfigure(box, fill="#e3f4ff"))
            c.tag_bind(tag, "<Leave>", lambda _, box=box: c.itemconfigure(box, fill="#f7fcff"))
        if not self.expanded:
            self.public_entry.place_forget()
            self.public_send.place_forget()
            return

        rounded(c, 13, 77, w - 13, 156, 13, "#ffffff")
        label(25, 90, self.tr("player"), 8, muted, True)
        label(333, 90, self.tr("state"), 8, muted, True, anchor="center")
        for i, (name, state, _) in enumerate(self.rows[self.row_offset:self.row_offset + 2]):
            y = 113 + i * 23
            tag = f"player{i}"
            if self.monitoring_local:
                card = rounded(c, 20, y - 10, 269, y + 10, 7, "#f1f9ff")
                c.addtag_withtag(tag, card)
                c.create_text(47, y, text=name, anchor="w", fill=ink,
                              font=("Malgun Gothic", 9), tags=tag)
                if self.admin_chat is not None:
                    c.tag_bind(tag, "<ButtonRelease-1>", lambda _, name=name: self.admin_chat.open_direct(name))
                c.tag_bind(tag, "<ButtonRelease-3>", lambda event, name=name: self.player_menu(event, name))
                c.tag_bind(tag, "<Enter>", lambda _, card=card: c.itemconfigure(card, fill="#d8f1ff"))
                c.tag_bind(tag, "<Leave>", lambda _, card=card: c.itemconfigure(card, fill="#f1f9ff"))
            else:
                label(47, y, name, 9, max_width=218)
            bg, fg = {"active": ("#ddf7eb", "#176649"), "afk": ("#fff1d8", "#86591a")}.get(
                state, ("#e9f3fa", muted))
            rounded(c, 285, y - 9, 376, y + 9, 9, bg)
            label(330, y, self.tr(state), 8, fg, True, max_width=86, anchor="center")
            avatar_key = (name.casefold(), self.player_ids.get(name.casefold()))
            c.create_image(32, y, image=self.faces.get(avatar_key) or self.default_face,
                           tags=(tag,) if self.monitoring_local else ())
        if self.poll_avatars_later is None:
            self.poll_avatars_later = self.root.after(0, self.load_visible_avatars)
        if len(self.rows) > 2:
            label(264, 90,
                  f"{self.row_offset + 1}–{min(len(self.rows), self.row_offset + 2)} / {len(self.rows)}",
                  7, muted, anchor="e", max_width=65)
        label(17, 172, self.tr("chat"), 8, muted, True)
        if self.server_console:
            outline = rounded(c, w - 94, 159, w - 14, 180, 8, "#d8f1ff")
            c.addtag_withtag("console", outline)
            c.create_text(w - 54, 170, text=self.tr("console"),
                          fill=ink, font=("Malgun Gothic", 8, "bold"), tags="console")
            c.tag_bind("console", "<ButtonRelease-1>", lambda _: self.server_console.open())
            if (self.monitoring_local and not self.server_console.running
                    and self.status_message[0] == "offline"):
                start = rounded(c, w - 184, 159, w - 99, 180, 8, "#c5e8ff")
                c.addtag_withtag("start_server", start)
                c.create_text(w - 141.5, 170, text=self.tr("start_server"),
                              fill=ink, font=("Malgun Gothic", 8, "bold"), tags="start_server")
                c.tag_bind("start_server", "<ButtonRelease-1>", lambda _: self.server_console.start())
                c.tag_bind("start_server", "<Enter>", lambda _: c.itemconfigure(start, fill="#aee0ff"))
                c.tag_bind("start_server", "<Leave>", lambda _: c.itemconfigure(start, fill="#c5e8ff"))
        rounded(c, 13, 182, w - 13, 230, 12, "#f9fdff")
        if self.monitoring_local and self.admin_chat is not None:
            self.public_entry.place(x=14, y=237, width=292, height=26)
            self.public_send.place(x=313, y=237, width=67, height=26)
            label(17, 273, self.public_status.get(), 8, muted, max_width=w - 34)
        else:
            self.public_entry.place_forget()
            self.public_send.place_forget()
        for i, chat in enumerate(self.chat_lines.get().splitlines()[:2]):
            label(24, 196 + 19 * i, chat, 8, max_width=w - 48)

    def open_settings(self):
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        window = tk.Toplevel(self.root)
        self.settings_window = window
        window.title(self.tr("settings"))
        window.resizable(False, False)
        window.transient(self.root)
        window.attributes("-topmost", True)
        window.geometry(f"+{max(0, self.root.winfo_x() - 20)}+{self.root.winfo_y() + 52}")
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
        if self.admin_chat is not None:
            ttk.Button(frame, text=self.tr("blocked"), command=self.admin_chat.manage_blocks).grid(
                row=6, column=0, sticky="w", pady=(6, 0))
        ttk.Button(frame, text=self.tr("help"), command=self.open_help).grid(
            row=6, column=1, sticky="e", pady=(6, 0))
        bridge_note = self.bridge_problem
        if self.admin_chat is not None and not self.admin_chat.started:
            bridge_note = "bridge_wait"
        if bridge_note:
            ttk.Label(frame, text=self.tr(bridge_note), wraplength=270).grid(
                row=7, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(frame, text=self.tr("connect"), command=lambda: (self.connect(), window.destroy())).grid(
            row=5, column=1, sticky="e", pady=(8, 0))

    def open_help(self):
        window = tk.Toplevel(self.root)
        window.title(self.tr("help"))
        window.attributes("-topmost", True)
        window.transient(self.settings_window)
        window.resizable(False, False)
        content = ttk.Frame(window, padding=14)
        content.pack()
        for key in ("help_widget", "help_send", "help_whisper", "help_block", "help_setup"):
            ttk.Label(content, text=self.tr(key), wraplength=330, justify="left").pack(anchor="w", pady=4)
        if self.server_console:
            ttk.Label(content, text=self.tr("help_console"),
                      wraplength=330, justify="left").pack(anchor="w", pady=4)

    def select_chat_log(self):
        chosen = filedialog.askopenfilename(
            parent=self.settings_window,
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
        self.monitoring_local = self.local_endpoint == (host.casefold(), str(port))
        self.public_status.set("")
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
        self.player_ids = {
            item["name"].casefold(): item["id"]
            for item in (status or {}).get("sample", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
            and isinstance(item.get("id"), str) and PLAYER_UUID.fullmatch(item["id"].lower())
            and item["id"] != "00000000-0000-0000-0000-000000000000"
        }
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
        if self.monitoring_local and self.server_console and self.server_console.player_list is not None:
            states = {name.casefold(): (state, tag) for name, state, tag in rows}
            rows = [(name, *states.get(name.casefold(), ("unknown", "")))
                    for name in self.server_console.player_list]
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
        self.public_send.configure(text=self.tr("send"))
        for target in ("status", "detail"):
            key, values = getattr(self, target + "_message")
            self.message(target, key, **values)
        self.render(self.rows)
        self.show_chat()
        self.settings_window.destroy()
        self.open_settings()

    def render(self, rows):
        self.rows = rows
        self.row_offset = min(self.row_offset, max(0, len(rows) - 2))
        self.redraw()


if __name__ == "__main__":
    window = tk.Tk()
    Monitor(window)
    window.mainloop()
