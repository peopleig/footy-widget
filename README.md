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
DATA: The widgets are 304 x 208 logical pixels (clanker chose this comfortable size, I did not object, it is what it is)  
Below shown are the widgets:  

| ![United](./examples/Man_Utd.png) | ![Barca](./examples/Barca.png) |
| :---: | :---: |
| ![RM](./examples/Real_Madrid.png) | ![Bayern](./examples/Bayern.png) |   

(Swear I'm not glory hunting, I'm a Man United fan)  
It shows the upcoming match, home or away, the time and the opposition. If the match is going on, it shows the current score and time.  
Also shows the form and the standings in the leagues.  
Could not get data for the domestic knockout cups on the free tier, will try to get those in further versions  
The app allows you to move them around and arrange all the widgets in a 5x4 grid on your desktop. Stacking is not allowed  
Allows you to choose the colors of the background, text and border. Can also use a image for the background, which is why there's flowers on every single one of them. I like flowers.  

My desktop layout looks like this right now, the way I like it (btw I made that wallpaper myself)  
![Bg](./examples/desktop.jpg)  

## A bit of details
These desktop widgets need a Shell extension, because the real cards are not GTK windows which are kept open behind everything. They're drawing objects created inside the GNOME Shell (by `extension/cards.js`)  

The GNOME Shell uses Clutter and St for these objects.  
Basically the extension creates a layer in `global.window_group` and keeps that layer below ordinary application windows, excluding the desktop-type windows. Had to do this carefully because there were a few bugs in between which forced these cards above my current working windows.   
Had a lot of padding and spacing issues, so had to keep two separate stylesheets, `data/style.css` for the app and `extension/stylesheet.css` for the Shell.  

### Regarding scheduling and request limits
I had to be a bit stingy with the requests and live updates because the free tiers have a pretty strict allowance and rate limit.  
During a live match, the tracker puts in requests for the score and general updates every 2 minutes.  
There are separate schedules for standings, cached team info (like form and loans/transfers) and other details.  
Between matches, the tracker schedules a daily discover check or a wakeup shortly before the next followed kickoff. A timer can sleep until that deeadline.  

### Storage and event handling
The state is simply the collection of the priorities, matches, followed teams, widget settings and stuff. 
Using SQLite (no need for the big guns, just need to store preferences, cached data, a bit of quota bookkeeping, etc.)  

Events are also important, stuff like a goal, yellow/red card, offside, VAR overruling, penalty, etc.   
Dedicated popups for each of these events show up, I tried to design them well, but they're kinda stock right now. Will add a feature to allow custom animations and popups.  
App allows you to keep quiet hours and DND which stops the popups from being pushed onto your screen.  

### The build
Most application code is Js and Python, and building does not make one single native executable  
The build performs basic packaging work:
- Meson reads the `meson.build` and creates the build rules
- Ninja runs the required tasks
- `glib-compile-resources` bundles the XML layout, CSS and application icon into a `.gresource` file
- Launcher and desktop/D-Bus templates receive the chosen installation paths
- Installation copies the code, resources, extension, fonts and launchers into place
- The setup helper handles user configuration and desktop registration  

### Demo
The demo is a single python script, `scripts/test_everything.py`, which, contrary to its name, is not a test.  
It basically simulates a match over 2 minutes and the user can observe if all the features are working, and how everything looks during a match.  

## Future
The main UI of the app itself is kinda shit  
Most of the further work will be regarding that, but since I'm not a designer, there's a solid chance that, while looking wildly different from the current version, it continues to be shit.  
The other big issue is regarding compatibility across different distros and DEs, so I'll be focusing on that as well.  
Finally, there's a lot of bugs with the moving around of widgets, the top panel scores and the popups, because I messing with the GNOME Shell a bit (the logging in and out is extremely frustrating - damn the cache). Need to fix all of that  
