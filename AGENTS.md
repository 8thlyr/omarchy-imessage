# AGENTS.md — omarchy-imessage

Omarchy shell bar plugin (`8thlyr.imessage`) for BlueBubbles iMessage/SMS servers (including `8thlyr/imessage-box`).

## Layout

- `manifest.json` — Omarchy bar-widget manifest (`8thlyr.imessage`)
- `IMessage.qml` — `Panel` + `KeyboardPanel` UI, IPC (`open`, `close`, `toggle`, `unread`, `openChat`, `compose`, `refresh`), inbox, compose view, async thumbnail streaming, optimistic sends, clickable links, fast `WheelHandler` scrolling
- `IMessage.js` — pure parsing, bounds checks, markup neutralization, URL extraction, contact/chat suggestion filtering, optimistic message reconciliation, timestamp formatting
- `bridge.py` — zero-dependency Python 3 CLI for BlueBubbles 1.9+ REST API (`chats`, `messages`, `fetch-thumbs`, `send`, `react`, `new-chat`, `contacts`, `import-vcard`, `pick-vcard`, `open-attachment`, `pick-file`, `paste-clipboard`, `set-alias`, `set-muted`, `check`)
- `i18n/en.json` — English translation strings
- `install.sh` — installs into `~/.config/omarchy/plugins/8thlyr.imessage`, optionally writes `0600` config (`--from-imessage-box`, `--url`, `--password-file`, `--password-stdin`), validates, optionally imports contacts (`--import-contacts <file> [--push-to-server]`), optionally places on bar (`--put`/`--after <widget-id>`), optionally restarts shell (`--restart`), and supports `--check`
- `tests/` — JS unit + QML safety audit (`node --test tests/imessage.test.mjs`) and Python mock-server integration suite (`python3 tests/test_bridge.py -v`)

## Checks (run before every push/deploy)

```bash
node --test tests/imessage.test.mjs
python3 tests/test_bridge.py -v
omarchy plugin validate .
```

## Rules

- Never commit secrets, passwords, personal IPs, or personal hostnames. Credentials live only in `~/.config/omarchy-imessage/config.json` (mode `0600`) or `OMARCHY_IMESSAGE_*` env vars.
- Every QML `Text` element must declare `textFormat: Text.PlainText`, dynamic tooltip/notification strings must be markup-neutralized, and clickable links must allow only `http://` and `https://`.
- Never send live test messages to real contacts. Test `send` and `new-chat` against the in-process mock BlueBubbles server in `tests/test_bridge.py`.
- Reloading a live Omarchy desktop after QML changes requires `omarchy-restart-shell` (`./install.sh --restart`): `omarchy-shell shell reloadPlugins` does not replace an already-mounted bar widget instance in memory.
