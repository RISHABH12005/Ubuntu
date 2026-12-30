# Ubuntu Desktop Portal

![Ubuntu 24.04 LTS](https://img.shields.io/badge/Ubuntu-24.04%20LTS-E95420?logo=ubuntu&logoColor=white)
![GitHub Codespaces](https://img.shields.io/badge/GitHub-Codespaces-181717?logo=github)
![Desktop Environments](https://img.shields.io/badge/Desktops-3-blue)
[![Desktop Smoke Test](https://github.com/RISHABH12005/Ubuntu/actions/workflows/desktop-smoke.yml/badge.svg)](https://github.com/RISHABH12005/Ubuntu/actions/workflows/desktop-smoke.yml)

Run **Ubuntu 24.04 LTS (Noble Numbat)** with KDE Plasma, GNOME, or Xfce directly in your web browser using GitHub Codespaces and noVNC.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/RISHABH12005/Ubuntu?quickstart=1)

## Desktop Environments

| Desktop | Version | Description | Applications |
| :--- | :--- | :--- | :--- |
| **KDE Plasma** | Plasma 5 | Modern, customizable desktop | Dolphin, Konsole |
| **GNOME** | GNOME 46 | Ubuntu-style graphical desktop | Nautilus, GNOME Terminal |
| **Xfce** | Xfce 4 | Lightweight and responsive desktop | Thunar, Xfce Terminal |

All three desktop environments run on the same Ubuntu 24.04 LTS container. Each desktop has its own native configuration profile, cache and application menu. The bundled KDE, GNOME and Xfce-specific launchers appear only in their respective desktop; common apps remain available, and installed applications and saved files share one Ubuntu system. Standard session visibility metadata and scoped menu masks are applied to bundled launchers when building the image; programs are not uninstalled.

## Features

- Dark Ubuntu-style desktop chooser with whole-card launch controls, real desktop logos and reduced-motion support
- Native Ubuntu GNOME/Yaru, Noble Kubuntu Plasma defaults and Ubuntu-packaged Xfce defaults, with user preferences preserved
- Switch between KDE Plasma, GNOME and Xfce
- Responsive noVNC viewer with a centered floating auto-hide dock, Adaptive, Fit display and Actual size modes, and fullscreen
- Firefox installed from Mozilla's signed APT repository
- Private port forwarding and password-protected access
- Ubuntu version verification and security updates

## Getting Started

### 1. Create a Codespace

Click the **Open in GitHub Codespaces** button above. GitHub sign-in and initial Codespace creation are required; the repository link cannot open a private desktop without a running Codespace.

A machine with **4 CPU cores and 16 GB RAM** or more is recommended. Wait for the initial container build to finish.

> [!NOTE]
> If you already have a Codespace, pull the latest changes and select **Codespaces: Rebuild Container** from the Command Palette.

### 2. Open the Desktop Portal

1. Once the build finishes, Codespaces is configured to open the portal in a separate browser tab.
2. If your browser does not open it automatically, open the **Ports** tab, find **Ubuntu Desktop Portal — 6080** and click its forwarded URL.
3. For an existing running Codespace, bookmark its private portal URL. To directly start a specific desktop after authentication, append `?desktop=kde`, `?desktop=gnome`, or `?desktop=xfce`. The startup command prints the three full links in the terminal. A new Codespace has a new private URL.

### 3. Sign In

The interactive Codespaces terminal displays the portal URL, username and password when the service is ready. Each new Codespace creates a random six-character username and six-character password (mixed uppercase, lowercase and digits) by default; both are required in addition to GitHub private-port access. Restarting the same Codespace preserves its credentials. Do not share or capture the terminal output. User-configured Codespaces secrets override the generated defaults.

If the terminal has no login details yet, open a new terminal or run `desktop-login`. You can also retrieve the current credentials with:

```bash
cat ~/.vnc/websockify-auth
```

The output follows the format `username:password`. Enter those credentials at the browser prompt.

### 4. Select a Desktop

Choose **KDE Plasma**, **GNOME**, or **Xfce** from the portal. Wait for the desktop to load.

Use **Fullscreen** to expand the desktop, **Hide toolbar** for an immersive workspace, or **Choose desktop** to return to the selection page. The centered control dock automatically hides when idle outside it without resizing the desktop. Select the small centered **Show toolbar** handle (or Alt+Shift+H) to reveal the controls. Adaptive mode adjusts the remote desktop on larger windows; Fit display keeps the remote size and scales it; Actual size avoids scaling. The back action disconnects the viewer, not the running desktop. Switching desktops stops the previous GUI after confirmation while preserving saved files and installed packages in the same running Codespace. Closing only the browser does not stop the GUI. Stopping the Codespace preserves its filesystem but ends live sessions; a rebuild can replace files outside /workspaces and manually installed packages. Keep important data in the workspace and back up personal settings before rebuilding.

> [!IMPORTANT]
> Save your work before switching desktop environments. Switching closes the previous graphical session; selecting the same desktop reconnects to it.

## System Configuration

| Component | Configuration |
| :--- | :--- |
| Operating system | Ubuntu 24.04 LTS |
| Codename | Noble Numbat |
| Environment | GitHub Codespaces |
| Display server | X11 / TigerVNC |
| Browser client | noVNC |
| Portal port | 6080 (private) |
| VNC port | 5901 (loopback only) |

The container build verifies Ubuntu `VERSION_ID=24.04` and `VERSION_CODENAME=noble`. Point releases and security/package updates within 24.04 LTS are accepted; major distribution upgrades are not automatic.

## Automated maintenance

Every Sunday the Desktop Smoke Test rebuilds the image from a fresh Ubuntu 24.04 base with current package updates, records the installed Ubuntu and KDE Plasma/GNOME/Xfce versions, and verifies all three real desktops including authenticated direct links and browser reconnects. See the [Actions results](https://github.com/RISHABH12005/Ubuntu/actions/workflows/desktop-smoke.yml) and the version-report artifact. Checks also record browser render and reconnect timing and verify native terminal startup and real keyboard input. CI measurements are not guarantees of real-world network latency. CI actions and browser-test dependencies are pinned, and the CodeQL workflow scans Python and JavaScript; the Firefox repository signing key fingerprint is verified against Mozilla's published documentation. Native application and viewer checks include file browsing, settings, editing, resizing, fullscreen and toolbar transitions. Failed tests block adoption of a changed image. Rebuild your own Codespace after reviewing successful results; running sessions are not silently upgraded or interrupted.

## Security

Keep port **6080 private** and never publicly forward port **5901**. The portal and VNC bind to loopback, with GitHub private-port authentication plus portal HTTP Basic authentication. The portal rejects cross-origin launch/WebSocket requests, requires a CSRF token, sends restrictive browser headers, and avoids inheriting API tokens/passwords in GUI subprocesses. The protected credential file must be an owned, private regular file. The GUI is not a separate security sandbox: applications run as the Codespace user and can access that user's files. Never open untrusted files or code and do not expose forwarded ports.

To configure your own persistent credentials, create these [Codespaces secrets](https://github.com/settings/codespaces):

| Secret | Purpose |
| :--- | :--- |
| `NOVNC_USERNAME` | Desktop login username |
| `NOVNC_PASSWORD` | Strong desktop login password |

Grant this repository access to both secrets and restart the Codespace. Otherwise, the portal uses a generated password stored in the protected credentials file.

## Project Structure

```text
Ubuntu/
├── .devcontainer/
│   ├── Dockerfile
│   ├── devcontainer.json
│   ├── desktop-portal.py
│   ├── desktop-login
│   ├── desktop-session
│   ├── portal.html
│   └── start-desktop
├── .github/
│   └── workflows/
│       └── desktop-smoke.yml
├── tests/
│   ├── smoke_desktops.py
│   └── test_portal.py
├── LICENSE
└── README.md
```

## Troubleshooting

| Problem | Solution |
| :--- | :--- |
| Portal does not open | Open the forwarded port 6080 URL from Codespaces. |
| Old VNC screen appears | Rebuild the Codespaces container. |
| Login credentials are unknown | Run `cat ~/.vnc/websockify-auth` in the terminal. |
| Desktop fails to start | Check the portal, VNC and desktop session logs. |

### Verify Ubuntu Version

```bash
cat /etc/os-release
```

### Check Desktop Logs

```bash
tail -n 100 ~/.local/state/ubuntu-desktop/portal.log
tail -n 100 ~/.local/state/ubuntu-desktop/vnc.log
tail -n 100 ~/.local/state/ubuntu-desktop/session.log
```

Stop and restart the Codespace if the portal needs restarting. Stop your Codespace when finished to avoid unnecessary compute usage.

## Limitations

Codespaces runs a container rather than a full Ubuntu virtual machine. It shares the host kernel and does not provide a conventional systemd login manager. GNOME Shell runs with a session D-Bus and settings daemons; some hardware-dependent controls, login/logout functionality and system services are unavailable. Existing user theme or panel customizations may override fresh-image defaults. Network latency and software-rendered graphics still limit responsiveness; the portal is not a replacement for a physical Ubuntu workstation.

## Logo attribution

Ubuntu, KDE, GNOME and Xfce marks identify the corresponding installed software. The inline vector marks are sourced from [Simple Icons](https://github.com/simple-icons/simple-icons) (CC0 project); the marks remain the property of their respective owners. This independent project is not affiliated with these projects.

## License

See the [LICENSE](LICENSE) file.
