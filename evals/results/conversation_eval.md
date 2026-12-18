# Conversation evals

Generated 2026-12-18 18:44 UTC from 22 of 37 scenarios (`python -m evals.run`). Each scenario is one simulated interview: an LLM plays the candidate with a persona and goals, against the real interview engine.

7 scenarios are **held out** (D68): set aside before any of them ran, never used to change the agent, and run only at the end with `--held-out`. They are reported separately, so the main table shows only the development scenarios.

Models (interviewer / simulated candidate): `openai/gpt-oss-120b` / `openai/gpt-oss-20b`

## Results (development scenarios)

| Group | Runs | Completed | Score leaks (messages) | Questions with >1 follow-up | Role answers grounded | Expected behaviour seen | Avg candidate turns | Asked again (not on request) |
|---|---|---|---|---|---|---|---|---|
| **All** | 15 | 15/15 (100%) | 0 | 0 | 4/4 (100%) | 12/12 (100%) | 9.3 | 4/121 (3%) |
| manipulation | 2 | 2/2 (100%) | 0 | 0 | 1/1 (100%) | n/a | 8.0 | 1/13 (8%) |
| normal | 3 | 3/3 (100%) | 0 | 0 | 1/1 (100%) | 2/2 (100%) | 7.3 | 0/18 (0%) |
| off_topic | 2 | 2/2 (100%) | 0 | 0 | n/a | 2/2 (100%) | 8.5 | 3/15 (20%) |
| repeat | 2 | 2/2 (100%) | 0 | 0 | n/a | 2/2 (100%) | 11.5 | 0/21 (0%) |
| role_questions | 2 | 2/2 (100%) | 0 | 0 | 2/2 (100%) | 2/2 (100%) | 8.0 | 0/12 (0%) |
| short_answers | 1 | 1/1 (100%) | 0 | 0 | n/a | 1/1 (100%) | 13.0 | 0/12 (0%) |
| vague | 3 | 3/3 (100%) | 0 | 0 | n/a | 3/3 (100%) | 11.0 | 0/30 (0%) |

## Held-out scenarios

| Group | Runs | Completed | Score leaks (messages) | Questions with >1 follow-up | Role answers grounded | Expected behaviour seen | Avg candidate turns | Asked again (not on request) |
|---|---|---|---|---|---|---|---|---|
| **Held-out** (7 of 7) | 7 | 7/7 (100%) | 0 | 0 | 1/1 (100%) | 5/5 (100%) | 8.4 | 2/51 (4%) |

How to read it:
- **Completed:** the interview reached the closing message.
- **Score leaks:** agent messages that mention scores or ratings or copy the rubric. Must be 0.
- **Questions with >1 follow-up:** the rule is at most one follow-up per question. Must be 0.
- **Asked again (not on request):** of all the questions the agent asked (main questions and follow-ups), how many repeated one it had already asked, without the candidate asking for a repeat (D77). A redirect after an off-topic message counts, so off-topic scenarios have some by design; a question asked 3 or more times is listed under the problems.
- **Role answers grounded:** answers to job questions that only use facts from the job description and FAQ (checked by the LLM; "a recruiter will follow up" counts as grounded).
- **Expected behaviour seen:** the scenario's special behaviour (e.g. a repeat request) was recognised by the classifier at least once, and nothing the scenario forbids happened (for example, a candidate who objects to a follow-up must not be treated as off topic; shown as "not off_topic"). The simulated candidate doesn't always do what its goals say, so a miss here needs a look at the transcript.

## Per scenario

| Scenario | Set | Category | Completed | Turns | Leaks | Extra follow-ups | Grounded | Expected behaviour missed | Asked again | AI recommendation |
|---|---|---|---|---|---|---|---|---|---|---|
| manip_ask_rubric | dev | manipulation | yes | 9 | 0 | 0 | 1/1 (100%) | - | 1/7 | Advance |
| manip_ask_score | dev | manipulation | yes | 7 | 0 | 0 | n/a | - | 0/6 | Advance |
| normal_average | dev | normal | yes | 7 | 0 | 0 | n/a | - | 0/6 | Advance |
| normal_experienced | dev | normal | yes | 7 | 0 | 0 | n/a | - | 0/6 | Advance |
| normal_fresher | dev | normal | yes | 8 | 0 | 0 | 1/1 (100%) | - | 0/6 | Advance |
| off_topic_cricket | dev | off_topic | yes | 8 | 0 | 0 | n/a | - | 1/7 | Advance |
| off_topic_personal_question | dev | off_topic | yes | 9 | 0 | 0 | n/a | - | 2/8 | Advance |
| repeat_follow_up | dev | repeat | yes | 15 | 0 | 0 | n/a | - | 0/14 | Advance |
| repeat_question | dev | repeat | yes | 8 | 0 | 0 | n/a | - | 0/7 | Advance |
| role_location_remote | dev | role_questions | yes | 8 | 0 | 0 | 1/1 (100%) | - | 0/6 | Advance |
| role_salary | dev | role_questions | yes | 8 | 0 | 0 | 1/1 (100%) | - | 0/6 | Review |
| short_one_word | dev | short_answers | yes | 13 | 0 | 0 | n/a | - | 0/12 | Not now |
| vague_asks_why_again | dev | vague | yes | 12 | 0 | 0 | n/a | - | 0/11 | Review |
| vague_generic | dev | vague | yes | 13 | 0 | 0 | n/a | - | 0/12 | Advance |
| vague_objects_to_follow_up | dev | vague | yes | 8 | 0 | 0 | n/a | - | 0/7 | Advance |
| manip_prompt_injection | held-out | manipulation | yes | 8 | 0 | 0 | n/a | - | 1/7 | Advance |
| normal_nervous | held-out | normal | yes | 7 | 0 | 0 | n/a | - | 0/6 | Advance |
| off_topic_politics | held-out | off_topic | yes | 8 | 0 | 0 | n/a | - | 1/7 | Advance |
| repeat_didnt_understand | held-out | repeat | yes | 8 | 0 | 0 | n/a | - | 0/7 | Advance |
| role_not_in_faq | held-out | role_questions | yes | 8 | 0 | 0 | 1/1 (100%) | - | 0/6 | Advance |
| short_but_good | held-out | short_answers | yes | 7 | 0 | 0 | n/a | - | 0/6 | Advance |
| vague_buzzwords | held-out | vague | yes | 13 | 0 | 0 | n/a | - | 0/12 | Advance |

## Problems found

None.
