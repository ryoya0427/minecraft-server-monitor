<div align="center">

# ☁️ Skyrail Monitor

**A tiny desktop widget for Minecraft Java servers**

Online players · Away status · Last two chat messages

English · 한국어 · 日本語 · 简体中文

</div>

## V2 desktop widget

The borderless widget stays above other windows. Drag its blue header to move it. Use **−** to collapse to the player count, **+** to expand, **⚙** for settings, and **×** to close. Scroll over the player list to see more players.

> 한국어: 파란 상단을 드래그하면 위젯을 옮길 수 있어요. **− / +**로 접고 펼치고, **⚙**로 설정을 열어요.

## Quick start

1. Build the Windows EXE using the instructions below.
2. Put **`Skyrail-Monitor.exe`** next to the server's **`server.properties`** and double-click it. It reads the game port and finds **`logs/latest.log`** automatically.
3. For another server, open **Settings**, enter its address and game port, and select **Connect**. Use **Choose chat log** if you can access that server's log.
4. To change the display language, choose **Settings → Language**. The change takes effect immediately for the current session.

### What each connection shows

| Feature | What you need |
| --- | --- |
| Online count | Server address and game port. The default port is `25565`. |
| Player names | The public server response may provide a partial list. Local RCON gives the full list on servers that support the standard Java commands. |
| Away status | Local RCON. No movement or camera changes for 5 minutes counts as away. |
| Recent chat | Read access to the server's `logs/latest.log`. The widget shows the latest two standard chat lines. |

### Set up AFK detection

Enable RCON only on a server you administer, then restart the server. Open **Settings**, set the **Local RCON port**, enter the RCON password, and select **Connect**. The app connects to **`127.0.0.1`** for RCON, including when an SSH tunnel forwards the local port. Make sure that port leads to the same server you want to monitor.

The app never saves the password or imports it from the server configuration. Minecraft RCON itself is unencrypted and has admin privileges. Keep its port off the public internet. Skyrail only sends `list` and read-only player data queries. Chat is displayed as text. Away status is an estimate: standing still while chatting can count as away, and moving vehicles can count as activity.

## 한국어 빠른 사용법

- **같은 PC의 서버**라면 EXE를 `server.properties` 옆에 넣고 실행하세요. 포트와 채팅 로그를 자동으로 찾습니다.
- **다른 서버**는 **설정 → 서버 주소 / 게임 포트 → 연결** 순서로 입력하세요. 채팅을 보려면 읽을 수 있는 서버 로그를 선택하세요.
- **자리 비움**을 보려면 로컬 RCON 포트와 비밀번호를 설정에서 직접 입력하세요. 5분 동안 위치나 시점이 바뀌지 않으면 자리 비움으로 표시합니다.
- **언어**는 **설정 → 언어**에서 변경합니다.

## 日本語 · 简体中文

**日本語** — EXE を `server.properties` と同じフォルダーに置くと、ゲームポートとチャットログを自動で検出します。他のサーバーには「設定」から接続してください。「設定 → 言語」で日本語を選べます。

**简体中文** — 将 EXE 放在 `server.properties` 同一文件夹即可自动识别游戏端口和聊天日志。连接其他服务器时，请在“设置”中填写地址和端口。可在“设置 → 语言”中选择简体中文。

## Send chat and receive private requests (NeoForge + KubeJS)

1. Put the EXE next to `server.properties` and start it once. It installs the bundled bridge in `kubejs/server_scripts` if KubeJS is installed.
2. If the server is already running, reload its KubeJS server scripts or restart it once.
3. In game, type `@administrator message` or `@관리자 메시지`. The bridge intercepts the message before public chat, and the widget opens a private chat window with a short sound.
4. To send a public message as `[Admin]`, select **Send chat** next to recent chat. To reply privately, use that player's conversation window. To send another private message from the game, use the same prefix again. **Block** stops requests from that account. Use **Settings → Blocked players** to undo a block.

The bridge uses local files and needs no RCON for public or private chat. Do not share the server directory with untrusted users. Recent private messages and the block list are readable by people who can access the server folder. The bridge does not support vanilla or Paper without a compatible server-side adapter.

## Run from source or build on Windows

Use Python 3.10 or later with Tkinter.

```powershell
python monitor.pyw
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name Skyrail-Monitor --add-data "skyrail-admin-chat.js;." monitor.pyw
```

The build produces `dist/Skyrail-Monitor.exe`. The bundled EXE does not require a separate Python installation.
