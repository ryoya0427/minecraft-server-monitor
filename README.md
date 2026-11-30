<div align="center">

# ☁️ 마크 서버 모니터

**Minecraft Server Monitor**  
A tiny desktop widget for Minecraft Java servers

Online players · Away status · Last two chat messages

English · 한국어 · 日本語 · 简体中文

</div>

## V3: server console and moderation

Run the V3 EXE beside `server.properties` and open **Console**. If the server is running in another console, save and stop it there first. V3 must start the Java process itself before it can send commands or moderate players. NeoForge and Forge Windows argument files are detected automatically. With a standalone server, select the server JAR from its own folder.

- When the local server is offline, **Start server** is also visible next to **Console** on the widget. **Console → Start server / Save & stop** starts and stops the local server. Stopping sends Minecraft's `stop` command.
- **Console input** sends commands to the local process. You can include or omit the leading slash.
- **Right-click a player** to open **Whisper → Kick → Ban**. Ban shows a confirmation with the selected name.
- **Console → Banned players** reads the server's local ban list. Select a name and use **Unban** to send `pardon`.
- Console controls and moderation operate on the server process started by this app. They are not exposed as remote commands.

## V1 vs. V2

| | V1 | V2 |
| --- | --- | --- |
| Desktop UI | Compact Windows window with a title bar | Rounded, always-on-top widget. Drag to move and collapse to the online count. |
| Status and languages | Online count, optional local RCON for player names and AFK, four UI languages | Same features in the floating widget, plus Minecraft skin faces |
| Server log | Read-only preview of the last two public chat lines | Same preview, plus an inline chat composer on supported servers |
| Chat interaction | Read chat | Send public chat or reply to a private `@administrator` / `@관리자` request, with sound and per-player blocking |
| Server setup | Game port and log can be detected beside `server.properties` | Also installs the bundled KubeJS bridge when the EXE is in a compatible server folder |
| Private chat reliability | — | 2.0.3 reads messages saved with sequence numbers such as `1.0` and remembers the last processed request across app restarts. |

**V1과 V2의 차이** · V1은 접속자, AFK, 채팅 두 줄을 확인하는 작은 창이에요. V2는 접을 수 있는 최상단 위젯이며, KubeJS가 있는 서버에서는 공개 채팅 보내기와 관리자 1:1 대화가 추가돼요.

## V2 desktop widget

The borderless widget stays above other windows. Drag its blue header to move it. Use **−** to collapse to the player count, **+** to expand, **⚙** for settings, and **×** to close. Scroll over the player list to see more players.

> 한국어: 파란 상단을 드래그하면 위젯을 옮길 수 있어요. **− / +**로 접고 펼치고, **⚙**로 설정을 열어요.

## Quick start

1. Download the Windows EXE from [GitHub Releases](https://github.com/ryoya0427/minecraft-server-monitor/releases).
2. Put **`Minecraft-Server-Monitor.exe`** next to the server's **`server.properties`** and double-click it. It reads the game port and finds **`logs/latest.log`** automatically.
3. For another server, open **Settings**, enter its address and game port, and select **Connect**. Use **Choose chat log** if you can access that server's log.
4. To change the display language, choose **Settings → Language**. The change takes effect immediately for the current session.

### What each connection shows

| Feature | What you need |
| --- | --- |
| Online count | Server address and game port. The default port is `25565`. |
| Player names | The public server response may provide a partial list. Local RCON gives the full list on servers that support the standard Java commands. |
| Away status | Local RCON. No movement or camera changes for 5 minutes counts as away. |
| Recent chat | Read access to the server's `logs/latest.log`. The widget shows the latest two standard chat lines. |

## How the monitor uses the server log

- **Which file?** It opens the server's `logs/latest.log` when the EXE is beside `server.properties`. Otherwise use **Settings → Choose chat log** and select the current log file yourself. For remote servers, the game address alone does not provide log access.
- **What appears?** Every 1.5 seconds, the widget rereads up to the last 256 KiB of the current log and shows the last two recognizable UTF-8 chat lines. It recognizes standard `<Player> message` lines, optionally prefixed with `[Not Secure]`, and `[Admin]` lines. Startup messages, warnings, stack traces, and join/leave records are ignored. Custom chat formats may not appear.
- **What uses a different path?** The online count comes from the server status protocol. Player names and AFK can use local RCON. V2 sends chat and receives private requests via the KubeJS bridge's local JSON files, so private requests do not appear in the public chat preview.
- **Privacy.** The widget opens the selected log read-only and does not upload it. V2 stores recent private requests and the block list locally in the server folder. Keep that folder accessible only to trusted administrators.

**한국어** · 서버의 `logs/latest.log` 끝부분을 읽어 공개 채팅 두 줄만 보여줘요. 서버 주소만 넣으면 로그에 접근할 수 없으니, 자동 감지가 안 될 때는 **설정 → 채팅 로그 선택**에서 파일을 직접 지정하세요. 1:1 대화는 공개 로그에서 찾지 않고 KubeJS 연동 파일로 받아요.

### Set up AFK detection

Enable RCON only on a server you administer, then restart the server. Open **Settings**, set the **Local RCON port**, enter the RCON password, and select **Connect**. The app connects to **`127.0.0.1`** for RCON, including when an SSH tunnel forwards the local port. Make sure that port leads to the same server you want to monitor.

The app never saves the password or imports it from the server configuration. Minecraft RCON itself is unencrypted and has admin privileges. Keep its port off the public internet. The monitor only sends `list` and read-only player data queries. Chat is displayed as text. Away status is an estimate: standing still while chatting can count as away, and moving vehicles can count as activity.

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
2. If the server is already running, run `reload` in its console or restart it once. When upgrading from the previous name, close the old widget before opening the renamed EXE. The installer carries over the block list and keeps a disabled copy of the previous bridge.
3. In game, type `@administrator message` or `@관리자 메시지`. The bridge intercepts the message before public chat, and the widget opens a private chat window with a short sound.
4. Type below **Recent chat** and press **Enter** or **Send** to post publicly as `[Admin]`. To whisper without waiting for a request, click an online player's name and type in their conversation window. A private reply goes only to the selected online player. Click **Settings → Help** for descriptions of the controls. To send another private message from the game, use the same prefix again. **Block** stops requests from that account. Use **Settings → Blocked players** to undo a block.

The bridge uses local files and needs no RCON for public or private chat. Do not share the server directory with untrusted users. Recent private messages and the block list are readable by people who can access the server folder. The bridge does not support vanilla or Paper without a compatible server-side adapter.

## Player skin faces

The visible players' avatars are cropped from their public Minecraft skins. The monitor requests the public profile using a UUID from the server status when available, or looks it up by Minecraft name. Requests use the official profile and texture hosts over HTTPS, without Minecraft login credentials. Failed lookups use a built-in avatar. Avatars are cached only for the current app session.

## Security boundary

Anyone with a game server address can query its public status. The address and a Minecraft login do not grant access to the desktop chat controls. The game-side `@administrator` and `@관리자` prefixes only submit an incoming request under the player's Minecraft identity.

**Admin chat is authorized by server-folder access.** The local widget submits replies through `kubejs/minecraft-server-monitor-outbox.json`. Any user or process with write access to that file can submit messages as `[Admin]`. The bridge has no separate login for shared-folder users. Keep write access to the server folder, especially its `kubejs` directory, restricted to trusted server administrators and the account running Minecraft. For read-only chat previews, share only the log with read-only permissions.

**한국어** · 서버 주소와 게임 접속 권한만으로는 `[Admin]` 메시지를 보낼 수 없어요. 서버 폴더의 `kubejs` 파일에 쓸 수 있으면 관리자 메시지를 보낼 수 있으므로, 그 폴더의 쓰기 권한은 서버 관리자에게만 주세요.

## Run from source or build on Windows

Use Python 3.10 or later with Tkinter.

```powershell
python monitor.pyw
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --name Minecraft-Server-Monitor --add-data "minecraft-server-monitor-admin-chat.js;." monitor.pyw
```

The build produces `dist/Minecraft-Server-Monitor.exe`. The bundled EXE does not require a separate Python installation.
