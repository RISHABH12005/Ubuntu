# Ubuntu Desktop Portal

Use **Ubuntu 24.04 LTS (Noble Numbat)** directly in your browser with GitHub Codespaces. No local Ubuntu installation is needed.

[Open in GitHub Codespaces](https://codespaces.new/RISHABH12005/Ubuntu?quickstart=1)

## Choose your desktop

| Desktop | Best for |
| --- | --- |
| KDE Plasma | A customizable, feature-rich desktop |
| GNOME | The familiar Ubuntu desktop experience |
| Xfce | A lightweight, responsive desktop |

## Get started

1. Sign in to GitHub and open the Codespace using the link above. A 4-core, 16 GB RAM machine is recommended.
2. Wait for the build to finish. Open the portal from the **Ports** tab (port **6080**) if it does not open automatically.
3. Run `desktop-login` in the terminal to see your private portal link and login details.
4. Sign in to the portal, choose your desktop and click **Launch**.

## Using the desktop

- Use the top-center dock to switch desktops, change display size or enter fullscreen.
- The dock automatically hides; use the centered handle or **Alt+Shift+H** to show it again.
- All three desktops share the same Ubuntu files and installed applications, but have their own menus and settings.
- Save your work before switching: the previous graphical session closes. If a desktop appears blank, try waking it first; the dock’s **Restart** action explicitly restarts only that desktop after confirmation.
- The base image includes lightweight native utilities and one shared PDF viewer and browser. Add optional software using `sudo apt install <package>` when needed; Snap Store requires a supported snapd/systemd and confinement environment and is not bundled in this Codespaces container.

## Keeping your work safe

- Closing the browser disconnects the viewer, not the desktop.
- Stopping the Codespace ends live sessions but preserves saved files and installed apps.
- Before rebuilding, back up important data and settings. Files outside `/workspaces` and manually installed apps may be replaced.
- Keep port **6080 private**, never expose port **5901**, and do not share your login details. You can set stronger credentials using the `NOVNC_USERNAME` and `NOVNC_PASSWORD` Codespaces secrets.
- Stop your Codespace when finished to avoid unnecessary compute usage.

## Updating and troubleshooting

For an existing Codespace, pull the latest changes and use **Codespaces: Rebuild Container** only after backing up. If the portal does not open, check port 6080 or restart the Codespace.

This is a Linux container, not a full virtual machine. Some hardware and system settings may be unavailable. See the [automated tests](https://github.com/RISHABH12005/Ubuntu/actions) and [security policy](SECURITY.md) for more details.

Desktop marks identify their respective projects; this is an independent project. Icons are sourced from [Simple Icons](https://github.com/simple-icons/simple-icons).

[License](LICENSE)
