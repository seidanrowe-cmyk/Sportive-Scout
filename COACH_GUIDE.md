# Sportive Scout: how to start it

Sportive Scout runs on your own computer and opens in your web browser. It's free
to use. Nothing is uploaded anywhere: your film and reports stay in this folder.

## What you need (one time)

1. **Python**, a free program the app runs on.
   Download it from **https://www.python.org/downloads/** and install it.
   - **Mac:** open the downloaded file and click through the installer.
   - **Windows:** open the downloaded file. On the first screen, tick
     **"Add python.exe to PATH"**, then click **Install Now**.
2. **Internet** the first time you start the app, so it can fetch its parts
   (a few hundred MB, one time only).

## Start the app

1. Unzip the Sportive Scout folder somewhere easy to find, like Documents.
2. Open the folder and double-click:
   - **Mac:** `Start Sportive Scout (Mac).command`
   - **Windows:** `Start Sportive Scout (Windows).bat`
3. A black window opens and sets things up. **The first time takes a few minutes.**
   After that it starts in seconds.
4. The app opens in your web browser. If it doesn't, open your browser and go to
   **http://localhost:8501**
5. **Keep the black window open** while you use the app. Close it when you're done.

## Using it

- **Try the demo:** in the left sidebar, pick **Sample (fake demo)**. The teams in
  it are made up. Start with the **⭐ Summary** tab.
- **Your own games:** pick **My games**, then **Add a game**.
  1. **Get the game video onto the computer first** (for example download it from
     Google Drive into **Downloads**).
  2. Under **Pick it from this computer**, choose it from the list. If it isn't
     listed, paste where it is (Mac: in Finder, hold **Option**, right-click the video,
     **Copy ... as Pathname**; Windows: hold **Shift**, right-click it, **Copy as
     path**), or click **Look again** if you just downloaded it.
  3. Wait for the green **✅ Ready** line with the game's length. The video is read
     right where it is, so even a 6 GB game is ready in a second.
  4. Say which team is which, pick the shirt colors, **Save game**, and press
     **▶️ Analyze this game**. Do this for one game of your team and one game of the
     opponent to get the scouting report and game plan.
- The first analysis downloads a small video-reading model (about 36 MB).
- Analyzing a full game on a laptop takes a while. Keep the page and the black
  window open until it finishes.

## Claude's close look (optional, costs money)

Everything above is free. In **⚙️ Settings** there's a spot for a **Claude API key**.
It's only for an extra feature where Claude looks closely at key moments (shots,
set pieces, crosses). Leave it empty and the app works fine without it.

An API key comes from **console.anthropic.com** and is billed by use, separately
from any Claude chat plan. The app stops each game's close look at about $3.44.
Never paste someone else's key: it bills their account.

## If something goes wrong

- **Mac says the file "can't be opened" or is from an "unidentified developer":**
  right-click the file and choose **Open**, then **Open** again. If there's no
  Open button, go to **System Settings → Privacy & Security**, scroll down, and
  click **Open Anyway** next to the Sportive Scout message.
- **Windows shows "Windows protected your PC":** click **More info**, then
  **Run anyway**.
- **"Python ... isn't installed":** install Python (see the top of this guide), then
  double-click the start file again. On Windows, make sure "Add python.exe to PATH"
  was ticked; if not, run the Python installer again and pick **Modify**.
- **Setup stopped partway:** check the internet connection and double-click the
  start file again. It picks up where it left off.
- **The browser page says it can't connect:** the black window was closed. Double-click
  the start file again.
- **A Mac asks "Terminal would like to access files in your Downloads folder":**
  click **Allow**. That's the app looking for game videos. If you clicked Don't
  Allow, turn it back on in **System Settings → Privacy & Security → Files and
  Folders → Terminal**.
- **The game video isn't in the list:** paste its location (see **Using it** above),
  or move it into **Downloads** and click **Look again**.
- **"Upload a short clip" refuses the video:** it only takes clips up to 1 GB. Use
  **Pick it from this computer** for full games.
- **Start over completely:** delete the `.venv` folder inside the Sportive Scout
  folder (it may be hidden), then double-click the start file. Your games aren't
  in `.venv`, so they stay.
