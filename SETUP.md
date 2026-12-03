# Setup

For Ubuntu 24.04 with GNOME 46 (X11 or Wayland).

1. Download/clone this repository and open a terminal in its folder. Install dependencies:

   ```bash
   sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-gdkpixbuf-2.0 fontconfig gir1.2-adw-1 gir1.2-soup-3.0 gir1.2-secret-1 gjs meson ninja-build libglib2.0-dev-bin
   ```

2. Run `cp .env.example .env`. Open `.env` and paste your football-data.org and BigBallsData keys. Signup URLs are in the comments.
3. Install, enable login startup and pin the app:

   ```bash
   ./scripts/install.sh --enable-startup --pin --start
   ```

4. Log out and back in once. Open **footy.** from the app grid/dock to choose clubs and settings. Widgets and tracking run automatically afterwards.

5. To uninstall: run `/usr/bin/python3 scripts/uninstall.py`  
   It removes the installed app/extension/startup/dock entries while retaining private settings, credentials and layouts. Locally modified installed files are retained and reported.

To update: run `./scripts/install.sh` again, then log out/in to load any desktop extension changes. Your settings are retained.  