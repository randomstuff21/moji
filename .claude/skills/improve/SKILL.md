---
name: improve
description: Improve Moji step by step, without the user, until the separate reviewer gives it 90 of 100 points in GOALS.md. Use when the user says to improve Moji, to continue the loop, or to work toward 9 out of 10.
---

# Improve Moji until it earns 9 out of 10

Everything that must survive is in files, so you can start here at any time: `GOALS.md` (goals, rules, what was given up), `tests/goals/history.json` (every score), `git log` and `PROGRESS.md`. Read `GOALS.md` completely first, then `CLAUDE.md`'s list of files to read for the part you change.

## Before the first step

- Work on the branch that is checked out, never on `main`. If there are changes that you didn't make, leave them alone and ask.
- Tell the user once: a test window opens on the second screen again and again, and other heavy programs make the results unfair.

## One round

1. **Measure**, unless the last entry in the history is from exactly this code:
   `venv/Scripts/python -W ignore -X utf8 -m tests.goals` (about 8 minutes, run it in the background).
2. **Pick** the goal that would raise the score most: points still missing × how likely it is to work, for the effort. Put bugs that users notice every minute before new features. Skip what is listed under "Tried and given up for now". Look at the reviewer's list of problems too.
3. **Find the real cause.** Measure where the time goes or catch the moment in pictures (`dist/verify`, `--steps` of the on-screen check). Write one sentence: "X happens because Y, and I know that from Z". Without Z, keep looking.
4. **Change one thing.** For something that must be built, write its test in `tests/goals/features/` first, from the table in `GOALS.md`, and see it fail.
5. **Check quickly** while working: `-m tests.goals --only speed`, or only the scene that shows it (the `verify` skill). Also try it with other texts: `--only speed --vary 12`.
6. **Measure everything again** with `--note "what you changed, in a few plain words"`.
7. **Decide.** Results differ a little each time. If something fell, measure that part twice more with `--only`: it only counts as noise if it comes back.
   - It helped and nothing else got worse: **keep** it. Update the docs file, add tests for bugs you fixed, commit the code together with `GOALS.md` and `tests/goals/history.json`.
   - Otherwise **undo** it: `-m tests.goals --undone`, then restore only the files you changed. Commit the history, so that the graph shows the try.
8. After **3 failed tries** at one goal, write what you tried, the numbers and the likely limit under "Tried and given up for now" in `GOALS.md`, commit, and move on.
9. Go on with the next round. Don't stop to ask what GOALS.md or CLAUDE.md already answers.

## The review

Ask for one when the measured score has risen by about 10 points since the last review, when a goal that only the reviewer can judge was worked on, and when nothing measurable is left to improve. If the app's code has changed since the last memory run, first run `-m tests.goals --memory`. Commit before the review.

- Start a **new** agent each time (`moji-reviewer`, or a general one that is told to follow `.claude/agents/moji-reviewer.md`). Give it only this: "Grade Moji. Follow .claude/agents/moji-reviewer.md." Don't tell it what you changed, what score you expect or what is hard. Never continue an earlier reviewer.
- Don't touch the PC's screen or run anything heavy until it is done.
- Put its grade in with `-m tests.goals --add-review dist/goals/review.json` and commit. Never change its points, evidence or problems. If it made a mistake about facts, start another new reviewer.

## When to stop

- The reviewer gives 90 or more: run all tests once, update `PROGRESS.md`, and tell the user the grade, what changed and how to try it.
- Every goal left is given up or needs a decision from the user: stop and say which ones and why, with one clear question.
- The same measurement fails to run three times: stop and show the reason.

## Rules that are easy to break

- **Never change a test, a limit or a target in `GOALS.md` without showing the user the change and getting a yes first.** Adding a new, stricter test is fine. If you think a test is wrong, leave it alone and tell the user at the end.
- Everything under "Rules" in `GOALS.md`. Making the score go up without making Moji better is the worst result there is.
- Ask the user before adding a feature that isn't in `GOALS.md` or changing a product decision, before anything that costs money, and before downloading anything large.
- Push only if the user said so. Never merge into `main`, never push a tag.
- Never overwrite `dictionary.pkl` or any real setting. Stop only programs that you started.
