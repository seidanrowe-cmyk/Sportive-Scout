# Full test, fixes and new front end

Method: superpowers (systematic-debugging, writing-plans, test-driven-development,
verification-before-completion) and agent-skills (frontend-ui-engineering,
shipping-and-launch). Every problem below was reproduced or traced to a line before
it became a task. A task is done when its test passes and it was seen working in the app.

## What a coach runs into today

| # | Problem | Cause | Task |
|---|---|---|---|
| 1 | Extra-wide film: "Couldn't find enough players", after the whole film was watched | The picture is shrunk to 1600 px and cut into 6 fixed tiles, so players are 15 px tall. The pitch math also assumes a camera that turns. | A |
| 2 | Small broadcast video (640x360): no players found | Same fixed tiles | A |
| 3 | A bad film is only reported at the very end | No early check | A |
| 4 | Every free report says "Create few chances (0 shots per 90)" and "Hard to create chances against" | The free tracking can't see shots, and the rules read "not seen" as "zero" | B |
| 5 | A handful of frames becomes a "strong pattern" | Rules about shares of the game have no minimum sample | B |
| 6 | No place to type goals, though the app says to | The form always saves `goal_times: []` | C |
| 7 | One film of U-High vs George Washington has to be added and watched twice | A report only reads films where the team is the "analyzed" one | B |
| 8 | Fixing a wrong shirt color means adding the game again, and the two copies are added together | No edit or delete; stats sum every game with that team name | C |
| 9 | 2nd half drawn backwards when halftime is left empty | Sides only switch if "2nd half kicks off at" is filled in, and the form calls it optional | C |
| 10 | Shirt colors start on white and red, so forgetting them swaps the teams | Preselected answers | C |
| 11 | The page freezes during analysis, and closing it stops the work | Analysis runs inside the page | D |
| 12 | A quick test is thrown away when the full run starts | The saved-settings check includes the length | D |
| 13 | Switching to another opponent needs a text editor | Only the last game added sets the matchup | C |
| 14 | "Check on film at 12:30" can't be clicked | No player in the app | D |
| 15 | Looks like a data tool: emoji menus, "games.yaml", "avg confidence 0.65" | Streamlit's look and programmer words | E |

## Tasks

- [ ] **A. Film of any shape.** `detector.py` picks tiles from the picture's real size;
  `pitch.py` / `tracking.py` handle a fixed camera that sees the whole pitch; the first
  minute is checked before the long run.
- [ ] **B. Honest findings.** `insights.py` only talks about shots when something that can
  see shots looked; minimum samples; `aggregate.py` reads one film from both sides.
- [ ] **C. Games you can add, edit, delete and match up.** `games_store.py` + the add-game page.
- [ ] **D. Analysis in the background.** `src/jobs.py`: progress, stop, resume, quick check
  kept. Film plays in the app at any time mentioned in the report.
- [ ] **E. A real website.** Flask + plain HTML/CSS/JS in `src/web/`, replacing Streamlit.
  Home page with scroll-craft, library, add-game flow, report, print.
- [ ] **F. Real film.** U-High vs George Washington, start to finish, as a coach.

## Watch for

- Two different films of the same team still add up; the same film never counts twice.
- A game saved by the old app opens in the new one without re-entering anything.
- Closing the laptop mid-analysis loses at most one moment.
- Film the browser can't play still shows a still picture at each time.
- Only this computer can reach the app, and other websites can't send it commands.
