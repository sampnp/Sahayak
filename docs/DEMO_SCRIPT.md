# 90-second demo video: script

A plan for recording a short screen video of Sahayak for the README and job applications. Viewers are
recruiters and engineers who won't install the project, so the video should show **what it does** and
**why it can be trusted**, quickly. Follow the shot list, speak the lines in your own words, and keep each
shot short. Your first take doesn't need to be perfect.

## Before you record (about 15 minutes, once)

1. Start the app as usual (API in terminal 1, dashboard in terminal 2; see [HOW_TO_RUN.md](HOW_TO_RUN.md)).
2. Run `.venv\Scripts\python -m scripts.seed_demo` and keep the printed candidate link.
3. Run `.venv\Scripts\python -m scripts.seed_samples` so the Analytics page has data.
4. **Do one full voice interview beforehand** with the demo candidate link, in your own voice. Ask one job question
   in it (for example "What is the salary?"). A real interview takes a few minutes, so the video shows only a
   few seconds of a live call and then this finished report.
5. Open that candidate's report once and check it shows the recording, scores with quotes, and the Sources
   under the salary answer.
6. Create a second test candidate whose link you can open live for shot 3.
7. Close other windows and notifications. Zoom the browser to about 110% so text is readable in the video.
8. Recording: press **Win + G** (Xbox Game Bar), then the record button, or **Win + Alt + R**. It saves an MP4
   in `Videos\Captures`. Turn the microphone on in Game Bar if you speak while recording; or record without sound
   and add the voice later.

## Shot list (about 90 seconds)

| Time | On screen | What you say |
|---|---|---|
| 0:00–0:08 | README top on GitHub, or the dashboard's login page | "This is Sahayak, an AI agent that runs first-round screening interviews, in text or voice, and writes an evidence-based report. A human recruiter always makes the decision." |
| 0:08–0:20 | Log in as `demo@sahayak.local`. **Screenings**: open the demo screening (questions, 1/3/5 rubric, job description, FAQ) | "A recruiter creates a screening: the questions, a short rubric for each, and the job description and FAQ the agent may answer from." |
| 0:20–0:35 | **Candidates**: add a candidate, show the link (shown once). Open the link in a new tab, accept the notice, click **Start voice interview**, let the agent's greeting play for a few seconds | "Each candidate gets a private link. They see a consent notice first: they're talking to an AI, it's recorded, and a human decides. Then the interview runs in the browser, by voice." |
| 0:35–0:58 | **Report** of the interview you did beforehand: press play on the recording for 2–3 seconds, scroll to a score card with quotes, open **Sources** under the salary answer | "After the call, a judge scores each answer against the rubric. Every score has to quote the candidate's exact words, and code checks those quotes. Job questions are answered only from the FAQ, and the recruiter can see which part was used." |
| 0:58–1:10 | On one score card: **Correct this score**, pick a number, type a short reason, save. Show the **Correction history** | "The recruiter can disagree. Changing a score needs a reason, and every change is kept in a history. The AI's original score is never overwritten." |
| 1:10–1:22 | **Analytics** page, then the README **Results** section | "I tested it with simulated interviews, including held-out ones it was never tuned on: no score leaks, at most one follow-up per question, and answers grounded in the FAQ. The evals also found real bugs, which I fixed." |
| 1:22–1:30 | README architecture diagram | "It's all free and local: FastAPI, Streamlit, Pipecat for voice, Groq's free tier for the models. Code and full docs are on GitHub." |

## Tips

- Don't read the lines word for word; say them naturally. Short pauses are fine. You can cut them later in the
  Windows **Clipchamp** app (free, built in).
- Don't show your `.env` file, a terminal with keys, or any real person's data. Use the demo data only.
- Check the numbers you mention against the README's Results section on the day you record, because they update
  as more evals run.
- If 90 seconds feels rushed, drop the Analytics shot first; the report shot is the most important one.
- After recording, upload the video (for example to YouTube as "unlisted", or attach it to the GitHub README),
  then replace the "Demo video: coming soon" line at the top of the README with the link.
