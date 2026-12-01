FROM mcr.microsoft.com/devcontainers/base:ubuntu-24.04
ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --only-upgrade base-files \
    && . /etc/os-release && test "$ID" = ubuntu && test "$VERSION" = "24.04.5 LTS (Noble Numbat)" \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl dbus dbus-x11 python3-aiohttp \
        tigervnc-standalone-server novnc xauth x11-utils x11-xserver-utils \
        libgl1-mesa-dri mesa-utils fonts-dejavu fonts-liberation \
        ubuntu-session gnome-shell gnome-settings-daemon gnome-control-center \
        gnome-terminal nautilus gnome-themes-extra yaru-theme-gtk yaru-theme-icon \
        gnome-shell-extension-ubuntu-dock gnome-shell-extension-appindicator gnome-shell-extension-desktop-icons-ng \
        kde-plasma-desktop kwin-x11 konsole dolphin \
        xfce4 xfce4-terminal xfce4-goodies \
    && install -d -m 0755 /etc/apt/keyrings \
    && curl -fsSL https://packages.mozilla.org/apt/repo-signing-key.gpg -o /etc/apt/keyrings/packages.mozilla.org.asc \
    && echo 'deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main' > /etc/apt/sources.list.d/mozilla.list \
    && printf 'Package: firefox*\nPin: origin packages.mozilla.org\nPin-Priority: 1000\n' > /etc/apt/preferences.d/mozilla \
    && apt-get update && apt-get install -y --no-install-recommends firefox \
    && command -v Xtigervnc && command -v gnome-shell && command -v startplasma-x11 && command -v startxfce4 \
    && test -f /usr/share/novnc/core/rfb.js \
    && rm -rf /var/lib/apt/lists/*

COPY start-desktop /usr/local/bin/start-desktop
COPY desktop-session /usr/local/bin/desktop-session
COPY desktop-portal.py portal.html /opt/desktop/
RUN cp -aL /usr/share/novnc /opt/desktop/novnc
RUN chmod +x /usr/local/bin/start-desktop /usr/local/bin/desktop-session
