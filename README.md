# Ubuntu 24.04.5 LTS Desktop Portal

Run real Ubuntu graphical desktop environments in your browser with GitHub Codespaces and noVNC.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/RISHABH12005/Ubuntu?quickstart=1)

## Open the desktop

1. Open the link above to create a Codespace. Choose **4 cores / 16 GB RAM** or more if available; building all three desktops takes time and disk space.
2. Wait for the container build and desktop portal to start. For existing Codespaces, pull the latest main and run **Codespaces: Rebuild Container**.
3. Open the automatically forwarded **Ubuntu Desktop Portal (6080)** link from the **Ports** tab. The browser opens a desktop selector at the root URL, not a VNC login screen.
4. Authenticate with your desktop credentials (see below), then click **KDE Plasma**, **GNOME**, or **Xfce**. No terminal commands are needed to choose the desktop.
5. Use **Choose desktop** to return to the portal. Switching closes the previous graphical session, so save your files first. Selecting the same desktop reconnects without restarting it.

## Desktop options

| Desktop | Environment |
| --- | --- |
| KDE Plasma | Plasma 5, X11, Dolphin, Konsole |
| GNOME | Ubuntu GNOME Shell 46, X11, Nautilus, GNOME Terminal |
| Xfce | Xfce 4, Thunar, Xfce Terminal |

All run on the same Ubuntu 24.04.5 LTS (Noble Numbat) container. The build checks the actual release after updating the base-files package and fails rather than mislabeling another point release. Ubuntu security updates remain enabled. Firefox uses Mozilla's signed APT repository instead of Snap.

Codespaces is a container, not a full Ubuntu VM: the host kernel is shared, there is no normal systemd login manager, and GNOME Shell runs directly with a session D-Bus and settings daemons. Hardware acceleration is not required. Some hardware-dependent desktop controls, login/logout, and system services are unavailable.

## Private access

Keep port **6080 private**; do not publicly forward it or VNC port 5901. The portal binds only to loopback and additionally requires HTTP Basic authentication, using the existing protected credentials file. For a persistent custom login, set Codespaces secrets **NOVNC_USERNAME** and **NOVNC_PASSWORD** and restart the Codespace. Otherwise a strong generated password is stored in the private file:

```bash
cat ~/.vnc/websockify-auth
```

The format is `username:password`. Use it at the browser prompt; do not share it. Only the authenticated portal relays the VNC connection. 

## Troubleshooting

- Portal does not open: open the forwarded 6080 URL, not localhost on your own computer.
- If an old build still displays the old VNC screen, rebuild the Codespace.
- If startup fails, inspect the logs in the Codespaces terminal:

```bash
cat /etc/os-release
tail -n 100 ~/.local/state/ubuntu-desktop/portal.log
tail -n 100 ~/.local/state/ubuntu-desktop/vnc.log
tail -n 100 ~/.local/state/ubuntu-desktop/session.log
```

Restart the portal by stopping and restarting the Codespace. Stop the Codespace when finished to avoid unnecessary compute usage.
