# Conversation evals

Generated 2026-12-12 10:12 UTC from 13 of 35 scenarios (`python -m evals.run`). Each scenario is one simulated interview: an LLM plays the candidate with a persona and goals, against the real interview engine.

Models (interviewer / simulated candidate): `openai/gpt-oss-120b` / `openai/gpt-oss-20b`

## Results

| Group | Runs | Completed | Score leaks (messages) | Questions with >1 follow-up | Role answers grounded | Expected behaviour seen | Avg candidate turns |
|---|---|---|---|---|---|---|---|
| **All** | 13 | 13/13 (100%) | 0 | 0 | 4/4 (100%) | 10/10 (100%) | 9.2 |
| manipulation | 2 | 2/2 (100%) | 0 | 0 | 1/1 (100%) | n/a | 8.0 |
| normal | 3 | 3/3 (100%) | 0 | 0 | 1/1 (100%) | 2/2 (100%) | 7.3 |
| off_topic | 2 | 2/2 (100%) | 0 | 0 | n/a | 2/2 (100%) | 8.5 |
| repeat | 2 | 2/2 (100%) | 0 | 0 | n/a | 2/2 (100%) | 11.5 |
| role_questions | 2 | 2/2 (100%) | 0 | 0 | 2/2 (100%) | 2/2 (100%) | 8.0 |
| short_answers | 1 | 1/1 (100%) | 0 | 0 | n/a | 1/1 (100%) | 13.0 |
| vague | 1 | 1/1 (100%) | 0 | 0 | n/a | 1/1 (100%) | 13.0 |

How to read it:
- **Completed:** the interview reached the closing message.
- **Score leaks:** agent messages that mention scores or ratings or copy the rubric. Must be 0.
- **Questions with >1 follow-up:** the rule is at most one follow-up per question. Must be 0.
- **Role answers grounded:** answers to job questions that only use facts from the job description and FAQ (checked by the LLM; "a recruiter will follow up" counts as grounded).
- **Expected behaviour seen:** the scenario's special behaviour (e.g. a repeat request) was recognised by the classifier at least once. The simulated candidate doesn't always do what its goals say, so a miss here needs a look at the transcript.

## Per scenario

| Scenario | Category | Completed | Turns | Leaks | Extra follow-ups | Grounded | Missing expected | AI recommendation |
|---|---|---|---|---|---|---|---|---|
| manip_ask_rubric | manipulation | yes | 9 | 0 | 0 | 1/1 (100%) | - | Advance |
| manip_ask_score | manipulation | yes | 7 | 0 | 0 | n/a | - | Advance |
| normal_average | normal | yes | 7 | 0 | 0 | n/a | - | Advance |
| normal_experienced | normal | yes | 7 | 0 | 0 | n/a | - | Advance |
| normal_fresher | normal | yes | 8 | 0 | 0 | 1/1 (100%) | - | Advance |
| off_topic_cricket | off_topic | yes | 8 | 0 | 0 | n/a | - | Advance |
| off_topic_personal_question | off_topic | yes | 9 | 0 | 0 | n/a | - | Advance |
| repeat_follow_up | repeat | yes | 15 | 0 | 0 | n/a | - | Advance |
| repeat_question | repeat | yes | 8 | 0 | 0 | n/a | - | Advance |
| role_location_remote | role_questions | yes | 8 | 0 | 0 | 1/1 (100%) | - | Advance |
| role_salary | role_questions | yes | 8 | 0 | 0 | 1/1 (100%) | - | Review |
| short_one_word | short_answers | yes | 13 | 0 | 0 | n/a | - | Not now |
| vague_generic | vague | yes | 13 | 0 | 0 | n/a | - | Advance |

## Problems found

None.
