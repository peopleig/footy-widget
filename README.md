# footy.

A native football project for my incessant need to check the score.  
Gets you persistent desktop widget cards, a score indicator on your status bar, popups for important events in the match, and a normal app for configuring everything and viewing extra details.  

## Daily use

**footy.** installs as a normal app with the supplied **assets/Football.svg** icon and can be pinned to Ubuntu's apps dock. The background tracker starts at login without opening a window. Desktop cards restore their saved clubs, layouts and positions. The top-right score indicator appears while an eligible followed match is active and hides between games.

Open **footy.** from the dock/app grid for Settings, Following priorities, card management, standings or match details. Close the window to keep enabled background tracking running. **Stop Tracking** persists across reconnects/logins until explicit Resume. Settings includes **Start desktop widgets and tracking when I log in** and **Track in the background after closing the GUI**.

A first-time GNOME extension installation needs **one logout/login** for GNOME to discover it. Subsequent logins restore the tracker and cards automatically. This installation is per-user; no root service or browser runtime is required.

For a short fresh-laptop guide, see [SETUP.md](SETUP.md).

## Breakdown
The project is divided into 3 main pieces: a background tracker, the app window, and the desktop extension.  
1. **Background Tracker:** A Python process in the login session which fetches data, saves state, manages event notifications, etc.  
    The hidden management, in essence.
2. **App Window:** Again, a Python process, which uses GTK to let you inspect data and sends changes to the tracker  
3. **Desktop Extension:** The entire point of this project, which is basically JS loaded into GNOME Shell, to draw the desktop cards, the top-panel score, and the match-event popups.  

All the API calls are made by the Bakcground Tracker, and all the data the project shows is a culmination of careful and miserly API calling on free tiers of different providers.  
Communication between the local pieces takes place using D-Bus  

### Compatibility
Target environment is **Ubuntu 24.04** with **GNOME Shell 46**, using GTK 4 and libadwaita 1. The project has isolated desktop checks for both **Wayland** and **X11**.  
I have not tested any other distros or DEs, because, frankly, no one cares - shit's only going to run on my system  

## Widgets
The reason I wanted to make this were the widgets. **FotMob** provides these really cool widgets which I use on my phone, and I wanted something similar for my laptop.  
Below shown are the widgets:  

| ![Image 1](./examples/Man_Utd.png) | ![Image 2](./examples/Barca.png) |
| :---: | :---: |
| ![Image 3](./examples/Real_Madrid.png) | ![Image 4](./examples/Bayern.png) |   

It shows the upcoming match, home or away, the time and the opposition. If the match is going on, it shows the current score and time.  
Also shows the form and the standings in the leagues.  
Could not get data for the domestic knockout cups on the free tier, will try to get those in further versions  
The app allows you to move them around and arrange all the widgets in a 5x4 grid on your desktop. Stacking is not allowed  
Allows you to choose the colors of the background, text and border. Can also use a image for the background, which is why there's flowers on every single one of them. I like flowers.  
