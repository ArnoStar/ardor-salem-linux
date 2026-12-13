#!/bin/sh
# Install salemctl without pip: udev rule (needs sudo) + the script in ~/.local/bin.
set -e
cd "$(dirname "$0")"

echo "Installing udev rule (lets your user talk to the keyboard without root)..."
sudo install -m644 70-ardor-salem.rules /etc/udev/rules.d/70-ardor-salem.rules
sudo udevadm control --reload
sudo udevadm trigger --subsystem-match=hidraw --action=change

mkdir -p "$HOME/.local/bin"
install -m755 salemctl.py "$HOME/.local/bin/salemctl"
echo "Installed $HOME/.local/bin/salemctl"

if ! python3 -c 'import PIL' 2>/dev/null; then
    echo "Note: 'salemctl screen' needs Pillow (Arch: python-pillow, Debian/Ubuntu: python3-pil, Fedora: python3-pillow)."
fi
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "Note: add ~/.local/bin to your PATH." ;;
esac
echo "Done. Try: salemctl info"
