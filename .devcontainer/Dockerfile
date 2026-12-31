FROM mcr.microsoft.com/devcontainers/base:ubuntu-24.04
ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get upgrade -y \
    && . /etc/os-release && test "$ID" = ubuntu && test "$VERSION_ID" = "24.04" && test "$VERSION_CODENAME" = noble \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl gnupg dbus dbus-x11 python3-aiohttp python3-gi python3-pil xdg-utils desktop-file-utils shared-mime-info gvfs gvfs-backends \
        tigervnc-standalone-server novnc xauth x11-utils x11-xserver-utils xdotool \
        libgl1-mesa-dri mesa-utils fonts-dejavu fonts-liberation fonts-ubuntu fonts-noto-core fonts-noto-mono \
        ubuntu-session gnome-shell gnome-settings-daemon gnome-control-center gnome-menus \
        gnome-terminal nautilus gnome-text-editor gnome-calculator gnome-system-monitor gnome-clocks eog file-roller evince gnome-themes-extra yaru-theme-gtk yaru-theme-icon \
        ubuntu-settings ubuntu-wallpapers adwaita-icon-theme dconf-cli \
        gnome-shell-extension-ubuntu-dock gnome-shell-extension-appindicator gnome-shell-extension-desktop-icons-ng \
        kde-plasma-desktop kubuntu-settings-desktop kwin-x11 konsole dolphin breeze breeze-icon-theme systemsettings kate gwenview ark kcalc plasma-systemmonitor \
        xfce4 xfce4-terminal xfce4-goodies galculator mousepad ristretto xarchiver tumbler thunar-archive-plugin gtk2-engines-murrine gtk2-engines-pixbuf \
        greybird-gtk-theme elementary-xfce-icon-theme \
    && install -d -m 0755 /etc/apt/keyrings \
    && curl -fsSL https://packages.mozilla.org/apt/repo-signing-key.gpg -o /etc/apt/keyrings/packages.mozilla.org.asc \
    && test "$(gpg --batch --show-keys --with-colons /etc/apt/keyrings/packages.mozilla.org.asc | awk -F: '$1=="pub"{p=1;next}p&&$1=="fpr"{print $10;p=0}')" = '35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3' \
    && echo 'deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main' > /etc/apt/sources.list.d/mozilla.list \
    && printf 'Package: firefox*\nPin: origin packages.mozilla.org\nPin-Priority: 1000\n' > /etc/apt/preferences.d/mozilla \
    && apt-get update && apt-get install -y --no-install-recommends firefox \
    && command -v Xtigervnc && command -v gnome-shell && command -v startplasma-x11 && command -v startxfce4 \
    && test -f /usr/share/novnc/core/rfb.js \
    && rm -rf /var/lib/apt/lists/*

COPY configure-desktop-defaults.py configure_desktop_menus.py /opt/desktop/
RUN python3 /opt/desktop/configure-desktop-defaults.py
COPY start-desktop /usr/local/bin/start-desktop
COPY desktop-login /usr/local/bin/desktop-login
COPY desktop-session /usr/local/bin/desktop-session
COPY desktop-portal.py portal.html /opt/desktop/
RUN cp -aL /usr/share/novnc /opt/desktop/novnc
RUN chmod +x /usr/local/bin/start-desktop /usr/local/bin/desktop-session /usr/local/bin/desktop-login \
    && printf '\n# Show desktop login details only in an interactive Codespaces terminal.\nif [[ $- == *i* ]]; then /usr/local/bin/desktop-login; fi\n' >> /home/vscode/.bashrc
