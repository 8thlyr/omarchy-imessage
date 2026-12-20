#!/usr/bin/env bash
# Install and optionally configure the 8thlyr.imessage Omarchy shell plugin.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
plugin_id="8thlyr.imessage"
dest="${OMARCHY_PLUGIN_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins}/${plugin_id}"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy-imessage"
config_file="${config_dir}/config.json"

put_bar=false
put_after=""
restart_shell=false
check_only=false
bb_url=""
bb_password=""
bb_password_file=""
password_stdin=false
imessage_box_dir=""
import_vcard=""
push_contacts=false

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Install the 8thlyr.imessage plugin into ~/.config/omarchy/plugins/8thlyr.imessage
and validate it with `omarchy plugin validate`.

Configuration options (writes ~/.config/omarchy-imessage/config.json, mode 0600):
  --from-imessage-box <dir>  Read URL and password path from a local imessage-box checkout
  --url <http://host:port>   BlueBubbles server URL (e.g. http://127.0.0.1:1234)
  --password-file <path>     Path to a file containing the BlueBubbles server password
  --password-stdin           Read the BlueBubbles server password from stdin

Contacts options:
  --import-contacts <file>   Import an iPhone/iCloud .vcf vCard file locally
  --push-to-server           Also upload imported contacts to BlueBubbles (POST /api/v1/contact)

Bar and shell options:
  --put                      Place 8thlyr.imessage on the right section of the Omarchy bar
  --after <widget-id>        Place 8thlyr.imessage right after <widget-id> (implies --put)
  --restart                  Restart omarchy-shell so an already-loaded widget reloads QML
  --check                    Run read-only diagnostics (config, BlueBubbles API, tools, plugin)
  -h, --help                 Show this help
EOF
}

while (($# > 0)); do
  case "$1" in
    --put) put_bar=true; shift ;;
    --after)
      put_bar=true
      put_after="${2:-}"
      [[ -n "$put_after" ]] || { echo "Missing argument for --after" >&2; exit 2; }
      shift 2
      ;;
    --restart) restart_shell=true; shift ;;
    --check) check_only=true; shift ;;
    --url)
      bb_url="${2:-}"
      [[ -n "$bb_url" ]] || { echo "Missing argument for --url" >&2; exit 2; }
      shift 2
      ;;
    --password-file)
      bb_password_file="${2:-}"
      [[ -n "$bb_password_file" ]] || { echo "Missing argument for --password-file" >&2; exit 2; }
      shift 2
      ;;
    --password-stdin) password_stdin=true; shift ;;
    --from-imessage-box)
      imessage_box_dir="${2:-}"
      [[ -n "$imessage_box_dir" ]] || { echo "Missing argument for --from-imessage-box" >&2; exit 2; }
      shift 2
      ;;
    --import-contacts)
      import_vcard="${2:-}"
      [[ -n "$import_vcard" ]] || { echo "Missing argument for --import-contacts" >&2; exit 2; }
      shift 2
      ;;
    --push-to-server) push_contacts=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if $check_only; then
  status=0
  if [[ -d "$dest" ]]; then
    omarchy plugin validate "$dest" || status=1
    python3 "$dest/bridge.py" check || status=1
  else
    echo "plugin:      not installed at $dest" >&2
    omarchy plugin validate "$here" || status=1
    python3 "$here/bridge.py" check || status=1
    status=1
  fi
  exit "$status"
fi

if [[ -n "$imessage_box_dir" ]]; then
  box_abs=$(cd -- "$imessage_box_dir" && pwd)
  state_dir="$box_abs/state"
  bind_addr="127.0.0.1"
  bb_port="1234"
  if [[ -f "$box_abs/box.conf" ]]; then
    parsed_state=$(grep -E '^STATE_DIR=' "$box_abs/box.conf" | tail -n1 | cut -d= -f2- | sed 's/#.*//' | tr -d "\"'[:space:]" || true)
    if [[ -n "$parsed_state" ]]; then
      if [[ "$parsed_state" == /* ]]; then
        state_dir="$parsed_state"
      else
        state_dir="$box_abs/$parsed_state"
      fi
    fi
    parsed_bind=$(grep -E '^BIND_ADDR=' "$box_abs/box.conf" | tail -n1 | cut -d= -f2- | sed 's/#.*//' | tr -d "\"'[:space:]" || true)
    parsed_port=$(grep -E '^BB_PORT=' "$box_abs/box.conf" | tail -n1 | cut -d= -f2- | sed 's/#.*//' | tr -d "\"'[:space:]" || true)
    if [[ -n "$parsed_bind" && "$parsed_bind" != "0.0.0.0" ]]; then
      bind_addr="$parsed_bind"
    fi
    if [[ -n "$parsed_port" ]]; then
      bb_port="$parsed_port"
    fi
  fi
  pw_candidate="$state_dir/secrets/bluebubbles-password"
  [[ -f "$pw_candidate" ]] || { echo "Password file not found: $pw_candidate" >&2; exit 1; }
  bb_password_file="$pw_candidate"
  if [[ -z "$bb_url" ]]; then
    bb_url="http://${bind_addr}:${bb_port}"
  fi
fi

if $password_stdin; then
  IFS= read -r bb_password || true
  bb_password="${bb_password//$'\r'/}"
  [[ -n "$bb_password" ]] || { echo "No password received on stdin" >&2; exit 1; }
fi

if [[ -n "$bb_url" || -n "$bb_password" || -n "$bb_password_file" ]]; then
  mkdir -p "$config_dir"
  chmod 700 "$config_dir"
  BB_URL="$bb_url" BB_PW="$bb_password" BB_PW_FILE="$bb_password_file" CFG_FILE="$config_file" \
    python3 - <<'PY'
import json, os
from pathlib import Path

cfg_path = Path(os.environ["CFG_FILE"])
existing = {}
if cfg_path.is_file():
    try:
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = loaded
    except Exception:
        pass

url = os.environ.get("BB_URL", "").strip()
pw = os.environ.get("BB_PW", "").strip()
pw_file = os.environ.get("BB_PW_FILE", "").strip()

if url:
    existing["url"] = url
elif "url" not in existing:
    existing["url"] = "http://127.0.0.1:1234"

if pw:
    existing["password"] = pw
    existing.pop("passwordFile", None)
elif pw_file:
    existing["passwordFile"] = str(Path(pw_file).expanduser().resolve())
    existing.pop("password", None)

tmp = cfg_path.with_suffix(".json.tmp")
tmp.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
os.chmod(tmp, 0o600)
tmp.replace(cfg_path)
PY
  echo "wrote $config_file (0600)"
fi

mkdir -p "$dest/i18n"
install -m 644 "$here/manifest.json" "$dest/manifest.json"
install -m 644 "$here/IMessage.qml" "$dest/IMessage.qml"
install -m 644 "$here/IMessage.js" "$dest/IMessage.js"
install -m 755 "$here/bridge.py" "$dest/bridge.py"
find "$dest/i18n" -maxdepth 1 -type f -name '*.json' -delete
install -m 644 "$here"/i18n/*.json "$dest/i18n/"

omarchy plugin validate "$dest"
echo "installed $dest"

if [[ -n "$import_vcard" ]]; then
  import_args=("$dest/bridge.py" "import-vcard" "$import_vcard")
  if $push_contacts; then
    import_args+=("--push-to-server")
  fi
  python3 "${import_args[@]}"
fi

if $put_bar; then
  if [[ -n "$put_after" ]]; then
    omarchy bar put "$plugin_id" --after "$put_after"
    echo "placed $plugin_id after $put_after"
  else
    omarchy bar put "$plugin_id" --section right
    echo "placed $plugin_id on the right bar section"
  fi
fi

if $restart_shell; then
  if omarchy-restart-shell; then
    echo "restarted omarchy-shell"
  else
    echo "note: skipped omarchy-shell restart (session may be locked or headless)" >&2
  fi
fi
