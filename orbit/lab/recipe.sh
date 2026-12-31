# Builds the golden Sprite. It runs once, online, before the Sprite is sealed.
# Changing this file or the watcher changes the golden Sprite's name, so a new one is built.
set -eux
export DEBIAN_FRONTEND=noninteractive

apt-get update -q
apt-get install -y -q strace sqlite3 python3-venv

id runner >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /home/runner --shell /bin/bash runner
mkdir -p /home/runner /work /var/orbit /opt/orbit
chown runner:runner /work
chmod 700 /var/orbit /opt/orbit

# Programs get a short PATH, so the toolchains are linked into it.
for tool in python3 pip node npm npx; do
    ln -sf "$(mise which "$tool")" "/usr/local/bin/$tool"
done

# A headless browser. The Sprite is the sandbox, so the browser's own is off.
/usr/bin/python3 -m venv /opt/browser-installer
/opt/browser-installer/bin/pip install -q playwright==1.66.1
PLAYWRIGHT_BROWSERS_PATH=/opt/browsers /opt/browser-installer/bin/playwright install --with-deps chromium-headless-shell
shell="$(find /opt/browsers -type f -name chrome-headless-shell | head -1)"
printf '#!/bin/sh\nexec %s --no-sandbox --headless --disable-gpu "$@"\n' "$shell" > /usr/local/bin/chromium
chmod 755 /usr/local/bin/chromium

# Readers for the owner's files, so that no copy ever needs the internet to open one.
/usr/bin/python3 -m venv /opt/readers
/opt/readers/bin/pip install -q openpyxl==3.1.5 pypdf==7.4.2 defusedxml==0.7.1

# The watcher, readable by root only.
cp "$(dirname "$0")"/*.py /opt/orbit/

# Fail the build rather than ship a copy with a tool missing.
for tool in python3 node sqlite3 chromium strace; do
    su runner -s /bin/sh -c "PATH=/usr/local/bin:/usr/bin:/bin $tool --version"
done
su runner -s /bin/sh -c "/opt/readers/bin/python -c 'import openpyxl, pypdf, defusedxml'"
