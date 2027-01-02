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

**See what you'll get first:** click **Sample** at the top. The teams in it are made up.

**Your own game:**

1. Get the game film onto the computer, for example from Google Drive into
   **Downloads**. Any size is fine: the film is read where it is.
2. Click **Add a film** and pick it from the list. If it isn't there, click
   **Browse for it**.
3. Type the two team names and click the shirt each one wears in this film.
4. Move the slider under the picture to find kickoff, the end of the first half,
   the start of the second half and the final whistle. Press **Set to this picture** at
   each one. If your film stops when the game does, leave the final whistle empty.
5. Say which goal your team attacks in the first half.
6. Add the goals and the final score if you know them.
7. Click **Save and analyze**. You can close the page and come back, but leave the
   black window open and the computer awake.

When it's done, look at the picture with the colored boxes. If the two teams are the
wrong way round, click **The teams are swapped**. Then click **Open the report**.

### Check the goals, mark the shots

The app finds most goals by itself: after a goal both teams line up for a kickoff, and it
watches for that. Open your film and click **Check them on film**, then press **Yes, a
goal** or **Not a goal** for each one.

Always type the **final score**. Then the app knows how many goals there should be, and
the report says so in red if it's missing any.

To be sure nothing big got away, click **Mark moments** and scroll to **Every time players
were near a goal**. Press **Play them one after another** and the film skips everything else.
That's about half the game, and you can stop and carry on later.

It can't see shots, corners or fouls. To get them in the report, click **Mark moments**,
play the film, and add each one: who, what, and where on the pitch. If you mark every shot,
tick the box at the bottom and the report counts them. **The game** page then tells the
whole story: every goal, every chance, and which way the game went.

One film gives you a report on **both** teams. To prepare for a team you haven't
played, add one film of them and one of your own team, then choose both under
**Next game** on the Films page.

In the report, click any time (like **23:10**) to watch that moment. **Print packet**
saves a short PDF for your staff.

The first analysis downloads a small player-finding file (about 36 MB).

### Ask a question

Open the report and click **Ask**. Type what you want to know, like "What drills get us ready
for their press?" or "Who should we double-team?". Click any time in the answer to watch it.

It can only name a player if someone marked shirt numbers on the **Mark moments** page. The
free answers know the common questions. With an Anthropic key (see below) you can tick a box and
Claude answers anything, for at most $0.50 a question.

## Claude's close look (optional, costs money)

Everything above is free. On the **Settings** page there's a spot for an **Anthropic key**.
It's only for an extra feature where Claude looks closely at key moments (shots,
set pieces, crosses). Leave it empty and the app works fine without it.

An API key comes from **platform.claude.com** and is billed by use, separately
from any Claude chat plan. You choose how much Claude watches, and the app
stops at the price it shows: key moments (at most $3.44 a game), every time players are near
a goal (at most $11.18) or the whole game (at most $17.20).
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
- **The game video isn't in the list:** click **Browse for it**, or move it into
  **Downloads** and reload the page.
- **"Upload a short clip" refuses the video:** it only takes clips up to 1 GB. Pick
  full games from the list instead.
- **"No players found in this film":** the film has to show a wide side view of the
  pitch. Check that kickoff isn't set to a moment before the game starts.
- **Start over completely:** delete the `.venv` folder inside the Sportive Scout
  folder (it may be hidden), then double-click the start file. Your games aren't
  in `.venv`, so they stay.
