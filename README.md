<div align="center">

# omarchy-imessage

**iMessage in your Omarchy bar. Inline photos, replies, notifications. No Electron app.**

[![License: MIT](https://img.shields.io/badge/license-MIT-111827?style=flat-square)](LICENSE)
[![Omarchy Shell](https://img.shields.io/badge/Omarchy-Quickshell%20plugin-111827?style=flat-square)](#quickstart)
[![BlueBubbles 1.9+ Private API](https://img.shields.io/badge/BlueBubbles-1.9%2B%20Private%20API-0284c7?style=flat-square)](#requirements)
[![Thread load ~190ms](https://img.shields.io/badge/thread%20load-~190ms-16a34a?style=flat-square)](#architecture)
[![Zero runtime deps](https://img.shields.io/badge/runtime-QtQuick%20%2B%20Python%20stdlib-334155?style=flat-square)](#requirements)

[Quickstart](#quickstart) · [Contacts](#importing-iphone-contacts) · [Architecture](#architecture) · [Shortcuts & IPC](#shortcuts-settings-and-ipc) · [Security](#security)

<br>

<img src="assets/preview.png" alt="omarchy-imessage inbox, thread with inline image and clickable link, and new message compose view" width="900">

</div>

---

`omarchy-imessage` (`8thlyr.imessage`) puts your 10 latest iMessage and SMS conversations right in
the Omarchy bar. Click the icon to drop down your inbox, jump into any thread, view inline photos,
click links straight into your default browser, send images from disk or clipboard, start new
chats, and get click-to-open desktop notifications.

It connects to any [BlueBubbles](https://bluebubbles.app) 1.9+ server with Private API enabled.
Pair it with [8thlyr/imessage-box](https://github.com/8thlyr/imessage-box) for a full Mac-free
Linux iMessage stack, or point it at a Mac on your LAN or Tailscale.

```text
$ ./install.sh --check
config:      ok (/home/you/.config/omarchy-imessage/config.json)
BlueBubbles: ok (v1.9.12, http://100.x.y.z:1234)
Private API: on / helper connected
tools:       wl-paste=ok, xdg-open=ok, omarchy-notification-send=ok
```

## Quickstart

### With a local `imessage-box` server

If [8thlyr/imessage-box](https://github.com/8thlyr/imessage-box) runs on the same machine, pair in
one command (reads `box.conf` and `state/secrets/bluebubbles-password` automatically):

```sh
git clone https://github.com/8thlyr/omarchy-imessage.git && cd omarchy-imessage
./install.sh --from-imessage-box /path/to/imessage-box --put --restart
./install.sh --check
```

### With a remote BlueBubbles server (Tailscale, LAN, or Mac)

```sh
git clone https://github.com/8thlyr/omarchy-imessage.git && cd omarchy-imessage
printf '%s\n' '<bluebubbles-password>' | \
  ./install.sh --url http://100.x.y.z:1234 --password-stdin --put --restart
./install.sh --check
```

- Prefer placing it next to another widget? Pass `--after omamail` instead of `--put`.
- Prefer a manual config? Create `~/.config/omarchy-imessage/config.json` (mode `0600`) with
  `{"url": "http://127.0.0.1:1234", "password": "..."}` (or `"passwordFile": "/path/to/secret"`).
- Running from an agent or script? `install.sh` is non-interactive and idempotent; check
  `python3 bridge.py check --json` for machine-readable health output (`serverOk`, `privateApi`,
  `helperConnected`).

## Importing iPhone contacts

Get full contact names everywhere in ~15 seconds without turning on iCloud sync in your server VM:

1. **Export `.vcf`:** Open `icloud.com/contacts` -> `Ctrl+A` -> **Export vCard...** (or on iPhone
   iOS 16+: **Contacts** -> **Lists** -> press and hold **All Contacts** -> **Export**).
2. **Import:** Click the contacts icon inside the widget's **New message** header, or run:

```sh
./install.sh --import-contacts ~/Downloads/Contacts.vcf --push-to-server
```

- Local imports save to `~/.config/omarchy-imessage/imported-contacts.json` (`0600`).
- Adding `--push-to-server` uploads contacts to BlueBubbles (`POST /api/v1/contact`) so every
  BlueBubbles client on your tailnet (desktop, Android, web, agents) gets the names too.
- You can still rename any 1:1 number inline in its thread header. Resolution order: manual
  aliases (`aliases.json`) > imported vCard > BlueBubbles `/api/v1/contact`.

## Architecture

```text
  omarchy-shell (IMessage.qml / IMessage.js)
    |  argv-only Process calls (no shell, no credentials in QML)
    v
  bridge.py (Python 3 stdlib)
    |-- POST /api/v1/chat/query          -> top 10 chats + unread tracking + desktop alerts
    |-- POST /api/v1/message/query       -> ~25 ms thread text (0 blocking image downloads)
    |-- GET  /api/v1/attachment/:id      -> parallel 4-worker NDJSON thumbnail stream -> ~/.cache
    |-- POST /api/v1/message/text        -> optimistic instant send (Private API)
    |-- POST /api/v1/message/attachment  -> multipart upload (xdg-desktop-portal / wl-paste)
    |-- POST /api/v1/chat/new            -> start new iMessage or SMS threads
    |-- POST /api/v1/contact             -> batch vCard sync to BlueBubbles
    v
  BlueBubbles Server 1.9+ (imessage-box or macOS, Tailscale / LAN :1234)
```

## Shortcuts, settings and IPC

| Context | Action |
|---|---|
| Bar icon | Left-click toggles panel; right-click refreshes |
| Inbox | `j` / `k` or arrows move, `Enter` opens, `c` copies the latest recent 2FA code, `/` or `Ctrl+K` searches, `Alt+U` / `Ctrl+U` jumps to the next unread thread, `n` new message, `r` refresh, `Esc` clears search or closes |
| Thread / Compose | `Enter` sends, `Esc` clears or goes back, `Ctrl+Shift+C` copies the latest 2FA code in the open thread, `Ctrl+V` / `Ctrl+Shift+V` pastes text (or attaches clipboard image when no text is present) |
| Messages | Click any 2FA code pill (inbox banner, inbox row, or message bubble) to copy to clipboard; click any thumbnail for full resolution (`xdg-open`); click any `http(s)` link for default browser |
| Notifications | Click a normal notification to jump straight to that thread; 2FA notifications offer one-click **Copy `<code>`** (card click or button) plus **Open**; toggle mute from the bell icon in the inbox header |

Optional per-widget settings in `~/.config/omarchy/shell.json`:

```json
{
  "id": "8thlyr.imessage",
  "notifications": true,
  "autoCopy2fa": false,
  "pollIntervalSec": 15
}
```

IPC commands (bind any Hyprland hotkey or call from scripts):

```sh
omarchy-shell 8thlyr.imessage toggle
omarchy-shell 8thlyr.imessage compose
omarchy-shell 8thlyr.imessage openChat "<chat-guid>"
omarchy-shell 8thlyr.imessage copyCode
omarchy-shell 8thlyr.imessage unread
omarchy-shell 8thlyr.imessage refresh
```

## Requirements

- Omarchy desktop (`omarchy-shell`, `omarchy plugin`, `omarchy-notification-send`)
- Python 3 (stdlib only; PyGObject `gi` for the native portal file picker, or `zenity` fallback)
- `wl-clipboard` (`wl-copy` / `wl-paste`) for one-click 2FA code copy and clipboard image pasting, and `xdg-utils` (`xdg-open`) for links and attachments
- BlueBubbles Server 1.9+ with **Private API** enabled and helper connected

## Security

- Credentials live only in `~/.config/omarchy-imessage/config.json` (mode `0600`) or
  `OMARCHY_IMESSAGE_*` environment variables, read inside `bridge.py`. Passwords never enter QML,
  process argv, or Qt image URLs.
- Every QML `Text` element uses `textFormat: Text.PlainText`, dynamic tooltips and desktop
  notifications neutralize markup, links allow only `http://` and `https://`, and all subprocesses
  run with argv arrays (never a shell).

## Development

```sh
node --test tests/imessage.test.mjs
python3 tests/test_bridge.py -v
omarchy plugin validate .
```

## License

MIT. See [LICENSE](LICENSE).
