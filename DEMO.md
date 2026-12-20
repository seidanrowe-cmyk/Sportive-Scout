# Sunday demo: run-sheet (about 10 minutes)

For Zeidan, showing Sportive Scout to his coach on his own laptop on Sunday, Dec 20.
Updated Dec 20 for the new report menu and team boxes.
The rule for the day: **nothing gets analyzed live.** Every report is ready before
the coach sits down, so every click opens in a second.

## Today, before the demo (about an hour)

Your Dec 19 run worked on the real film. The Dec 20 update (better team boxes,
yellow referees, a big report menu) changes how players are measured, so both games
need to be analyzed again after you update.

1. **Update the app.** Merge the pull request "Every player on a team, referees in
   yellow, easy-to-find report" on GitHub, then run `git pull` in your copy.
2. **Restart it.** Close the black window, then double-click the start file again.
   The bottom of the sidebar should say **Dec 20 (every player on a team)**.
3. **Make sure the film is saved for both teams.** In **➕ Add & analyze a game**,
   the U-High vs George Washington film should be saved twice: once with **My team**
   = **U-High**, once with **The opponent we're scouting** = **George Washington**.
   Add whichever one is missing (pick the film from the list, wait for **✅ Ready**,
   teams, shirt colors, which way each attacks first, kickoff and halftime times,
   **Save game**).
4. **Quick test first.** For each game, tick **Quick test: only the first 5 minutes**
   and press **Analyze** (about a minute). In the check picture, 🟦 blue = the team
   being analyzed, 🟥 red = the other team, 🟨 yellow = referees, **GK** = keepers. If
   the teams are swapped, fix the shirt colors and test again.
5. **Full analysis of both games.** Untick the quick test and press **Analyze** for
   each one. Plan **30-40 minutes** for both. Keep the laptop plugged in and awake,
   and keep the page and the black window open. If it stops, press Analyze again: it
   picks up where it left off.
6. **Check the report.** Press **📊 Open the report**, or use the menu at the top:
   **⭐ Summary**, both team pages and **📋 Game plan**. Pick the one takeaway you'll
   lead with and find its timestamp in the film.
7. **Make the backup.** In **📋 Game plan**, press **Save all reports and PNGs to the
   reports folder** and **Download game plan (.md)**. Copy the `reports` folder to
   your phone or a USB stick.
8. **Rehearse once** with a timer, start to finish.

If there isn't time for steps 4-5, don't update. Whatever you analyzed on Dec 19
still opens, with the report in small tabs. The catch: the old version left many
opposing players gray, so the George Washington pages may have less in them.

## On Sunday, 10 minutes before

- Laptop charged and plugged in. Close other apps (video apps and games especially).
- Double-click the start file, wait for the browser page, pick **My games** in the
  sidebar and open **⭐ Summary** from the menu at the top. Leave it on that screen.
- Have the game film open in a video player in a second window, paused at your lead
  takeaway's timestamp.
- Turn off notifications (Focus / Do Not Disturb).

## The demo, minute by minute

| Time | Show | Say (in your own words) |
|---|---|---|
| 0:00-1:00 | Nothing on screen yet | "Breaking down film takes hours. This watches a whole game on my laptop for free and turns it into a one-page plan." |
| 1:00-3:00 | **⭐ Summary** | Walk through the 3 takeaways and the drill for this week. Point at the timestamps: "every claim says where to check it on film." |
| 3:00-4:00 | The video player | Jump to your lead takeaway's timestamp so the coach sees it really happened. |
| 4:00-6:00 | **🔴 George Washington (opponent)** | Formation without and with the ball, and the ball heat map. "This is where they like to play." |
| 6:00-7:30 | **📋 Game plan** | "Exploit their weaknesses" and "First 10-15 minutes checklist". |
| 7:30-8:30 | **🔵 U-High (you)** | One weakness of ours the app spotted. Coaches trust a tool that also finds our problems. |
| 8:30-9:30 | **➕ Add & analyze a game** | Show how a new game gets in: pick it from the list, ✅ Ready in a second. Don't press Analyze. |
| 9:30-10:00 | Back to Summary | Ask the coach: "Which game should I run next, and what would you want it to tell you?" |

## Be honest about these if they come up

- **Free vs. paid:** the free version tracks players and the ball: formations, heat
  maps, turnovers and presses. Shots, set pieces and crosses need the optional Claude
  close look, which costs about $3.44 a game on an Anthropic API account. Skip the
  shots charts if they're empty.
- **It's new:** it can be wrong, which is why every finding has a timestamp to check
  on the film. A linesman standing right next to a player in the same color can
  still get the wrong box.
- **Speed:** a full game takes roughly 15-20 minutes on a laptop, so you run it the
  night before, not during practice.
- **Privacy:** the film never leaves the laptop. Nothing is uploaded.

## If something goes wrong on Sunday

| Problem | What to do |
|---|---|
| Laptop is slow or the page won't load | Don't analyze anything. Close other apps, refresh the browser page. If it's still slow, show the saved `reports` folder (PNGs and game plan). |
| The browser says it can't connect | The black window got closed. Double-click the start file again (it starts in seconds after the first time). |
| A page says nothing was logged | You're on **Sample**, or the analysis didn't finish. Switch the sidebar to **My games**. If it's still empty, use the saved reports. |
| Laptop dies or won't start | Show the `reports` folder from your phone or USB stick. |
| The coach wants to see a new game analyzed | Offer to run it that night and send him the summary, or run the 5-minute quick test (about a minute) to show how it works. |
| Nothing works at all | Pick **Sample (fake demo)** in the sidebar. It always works, but say up front that those teams are made up. |
