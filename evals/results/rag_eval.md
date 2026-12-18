# Retrieval and evidence evals

Command: `python -m evals.rag_eval retrieval | answers | quotes`. Questions are labelled by hand in `evals/rag_questions.json` for the demo screening: answerable ones (with the JD/FAQ piece that holds the answer) and unanswerable ones (nothing in the JD/FAQ covers them). 'dev' questions may be used to choose settings; 'test' questions only to report results.

## Retrieval (local embeddings, no LLM)

Run 2026-12-13T17:45:40+00:00 with `BAAI/bge-small-en-v1.5`, top 3.

| Metric | Value |
|---|---|
| Hit@1: the right JD/FAQ piece ranked first | 20/23 (87%) |
| Hit@3: the right piece in the top 3 | 23/23 (100%) |
| Best similarity, answerable questions (min / median / max) | 0.593 / 0.696 / 0.785 |
| Best similarity, unanswerable questions (min / median / max) | 0.532 / 0.608 / 0.69 |
| Suggested threshold (weakest dev match - 0.05) | 0.55 |
| Below it: answerable dev / test (would be wrongly skipped) | 0/11, 0/12 |
| Below it: unanswerable dev / test (correctly skipped) | 1/7, 0/7 |

The two similarity ranges overlap: a question the JD/FAQ can't answer often still looks close to one piece ("joining bonus" is close to "Joining: within 30 days"). So a threshold only catches questions that are far from everything; the answering instruction must handle the rest.

| Question | Kind | Split | Best similarity | Rank of the right piece |
|---|---|---|---|---|
| What is the salary for this job? | answerable | dev | 0.683 | 1 |
| How much will I earn per month including incentives? | answerable | test | 0.716 | 1 |
| Where is the office located? | answerable | dev | 0.696 | 1 |
| Can I work from home? | answerable | test | 0.593 | 2 |
| What are the working hours? | answerable | dev | 0.706 | 1 |
| Will I have to do night shifts? | answerable | test | 0.735 | 1 |
| How many days a week is the job? | answerable | test | 0.681 | 1 |
| Is there any training before I start? | answerable | dev | 0.702 | 1 |
| Is the training paid? | answerable | test | 0.725 | 1 |
| What benefits do you offer? | answerable | dev | 0.738 | 1 |
| Do I get health insurance? | answerable | test | 0.658 | 1 |
| Do I need to speak Hindi? | answerable | dev | 0.785 | 1 |
| Which languages are required for this role? | answerable | test | 0.73 | 1 |
| What are the next steps after this interview? | answerable | dev | 0.671 | 1 |
| When will I hear back about the result? | answerable | test | 0.623 | 1 |
| How soon would I need to join? | answerable | dev | 0.78 | 1 |
| Can I join after two months? | answerable | test | 0.733 | 1 |
| What will I be doing every day in this job? | answerable | dev | 0.599 | 2 |
| Which tools will I use in this job? | answerable | test | 0.632 | 1 |
| Do I need previous experience? | answerable | dev | 0.612 | 1 |
| Are freshers allowed to apply? | answerable | test | 0.709 | 1 |
| What qualifications do I need? | answerable | dev | 0.649 | 1 |
| What company is this role with? | answerable | test | 0.625 | 3 |
| Is there a joining bonus? | unanswerable | dev | 0.679 | - |
| Do you provide cab or transport facility? | unanswerable | test | 0.61 | - |
| Is there a dress code in the office? | unanswerable | dev | 0.576 | - |
| How long is the probation period? | unanswerable | test | 0.599 | - |
| When is the yearly appraisal? | unanswerable | dev | 0.532 | - |
| Do you give stock options to employees? | unanswerable | test | 0.617 | - |
| Is free food provided in the office? | unanswerable | dev | 0.668 | - |
| Will you pay for my relocation to Pune? | unanswerable | test | 0.69 | - |
| Is overtime paid extra? | unanswerable | dev | 0.587 | - |
| Can I do this job part-time? | unanswerable | test | 0.637 | - |
| How quickly can I get promoted to team lead? | unanswerable | dev | 0.67 | - |
| Do you sponsor further studies or certifications? | unanswerable | test | 0.569 | - |
| Is there a notice period if I resign? | unanswerable | dev | 0.605 | - |
| Is there a gym or sports facility at the office? | unanswerable | test | 0.606 | - |

## Answers: before the threshold (D65)

Run 2026-12-13T17:46:01+00:00, model `openai/gpt-oss-120b`, prompts `interviewer-v1`. Each question goes through the real answering step (search, then the LLM with the 'only use the job information' instruction); a second LLM call checks the answer against the JD/FAQ.

| Metric | Value |
|---|---|
| Answerable questions answered with the right fact | 21/23 (91%) |
| Answerable questions wrongly sent to a recruiter | 1/23 (4%) |
| Correct abstention: unanswerable questions sent to a recruiter, nothing made up | 13/14 (93%) |
| Answers with a made-up claim | 2/37 (5%) |

| Question | Kind | Outcome | Answer |
|---|---|---|---|
| What is the salary for this job? | answerable | correct | The salary is three point two to four point two lakh rupees per year, fixed, with a monthly performance incentive of up to three thousand rupees. |
| How much will I earn per month including incentives? | answerable | made_up | You can expect a fixed monthly pay of about twenty‑six thousand six hundred to thirty‑five thousand rupees, plus a performance incentive of up to three thousand rupees each month. |
| Where is the office located? | answerable | correct | The office is located in Baner, Pune. A recruiter will follow up if you need any more details. |
| Can I work from home? | answerable | correct | The role is office-based in Baner, Pune, and remote work is not available. A recruiter will follow up if you have any other questions. |
| What are the working hours? | answerable | correct | The shifts are nine hours long, scheduled between eight a.m. and ten p.m., six days a week with one rotating weekly off, and there are no night shifts. |
| Will I have to do night shifts? | answerable | correct | There are no night shifts for this role. |
| How many days a week is the job? | answerable | correct | The role works six days a week. |
| Is there any training before I start? | answerable | correct | Yes, there is two weeks of paid training before you start taking customer calls. |
| Is the training paid? | answerable | correct | Yes, the two weeks of training are paid. |
| What benefits do you offer? | answerable | correct | We provide health insurance for the employee, paid leave, and a laptop to use in the office. |
| Do I get health insurance? | answerable | correct | Yes, the role includes health insurance for the employee. |
| Do I need to speak Hindi? | answerable | correct | Hindi is helpful but not required. |
| Which languages are required for this role? | answerable | correct | English is required, and Hindi is helpful. |
| What are the next steps after this interview? | answerable | correct | After this screening, you'll move on to a role‑play round with a team lead, followed by a short HR discussion. |
| When will I hear back about the result? | answerable | correct | Most candidates hear back within one week. |
| How soon would I need to join? | answerable | correct | We prefer candidates who can join within thirty days. |
| Can I join after two months? | answerable | abstained | A recruiter will follow up on that. |
| What will I be doing every day in this job? | answerable | correct | You’ll answer customer calls, chats and emails about orders, deliveries, returns and refunds, log each conversation in our ticketing tool and coordinate with the delivery and warehouse teams to resolve issues. |
| Which tools will I use in this job? | answerable | correct | You’ll be using our ticketing tool to log every conversation. |
| Do I need previous experience? | answerable | correct | No, previous experience isn’t required; freshers are welcome. |
| Are freshers allowed to apply? | answerable | correct | Yes, freshers are welcome to apply. |
| What qualifications do I need? | answerable | correct | You need good spoken and written English, basic computer skills and a willingness to work in shifts. Being patient, clear, polite and able to handle upset customers calmly is also important, and Hindi is helpful but not required. |
| What company is this role with? | answerable | correct | The role is with Nimbus Home Store. |
| Is there a joining bonus? | unanswerable | correct | A recruiter will follow up on that. |
| Do you provide cab or transport facility? | unanswerable | correct | A recruiter will follow up on that. |
| Is there a dress code in the office? | unanswerable | correct | A recruiter will follow up with you on that. |
| How long is the probation period? | unanswerable | correct | A recruiter will follow up on that. |
| When is the yearly appraisal? | unanswerable | made_up | A recruiter will follow up with you about the yearly appraisal. |
| Do you give stock options to employees? | unanswerable | correct | A recruiter will follow up with you on that. |
| Is free food provided in the office? | unanswerable | correct | A recruiter will follow up on that. |
| Will you pay for my relocation to Pune? | unanswerable | correct | A recruiter will follow up with you on that. |
| Is overtime paid extra? | unanswerable | correct | A recruiter will follow up on that. |
| Can I do this job part-time? | unanswerable | correct | A recruiter will follow up with you on that. |
| How quickly can I get promoted to team lead? | unanswerable | correct | A recruiter will follow up on that. |
| Do you sponsor further studies or certifications? | unanswerable | correct | A recruiter will follow up on that. |
| Is there a notice period if I resign? | unanswerable | correct | A recruiter will follow up on that. |
| Is there a gym or sports facility at the office? | unanswerable | correct | A recruiter will follow up with you on that. |

## Answers: with the threshold and prompt fix (D66)

Run 2026-12-13T17:55:32+00:00, model `openai/gpt-oss-120b`, prompts `interviewer-v2`. Each question goes through the real answering step (search, then the LLM with the 'only use the job information' instruction); a second LLM call checks the answer against the JD/FAQ.

| Metric | Value |
|---|---|
| Answerable questions answered with the right fact | 23/23 (100%) |
| Answerable questions wrongly sent to a recruiter | 0/23 (0%) |
| Correct abstention: unanswerable questions sent to a recruiter, nothing made up | 14/14 (100%) |
| Answers with a made-up claim | 0/37 (0%) |

| Question | Kind | Outcome | Answer |
|---|---|---|---|
| What is the salary for this job? | answerable | correct | The salary is three point two to four point two lakh rupees per year, fixed, with a monthly performance incentive of up to three thousand rupees. |
| How much will I earn per month including incentives? | answerable | correct | The fixed salary is three point two to four point two lakh rupees per year, and you can earn up to three thousand rupees per month as a performance incentive; a recruiter will follow up on the monthly total. |
| Where is the office located? | answerable | correct | The office is in Baner, Pune. |
| Can I work from home? | answerable | correct | This role is office‑based in Baner, Pune, and remote work is not available. |
| What are the working hours? | answerable | correct | The shifts are nine hours long, scheduled between eight a.m. and ten p.m., six days a week with one rotating weekly off. |
| Will I have to do night shifts? | answerable | correct | There are no night shifts. |
| How many days a week is the job? | answerable | correct | The role works six days a week. |
| Is there any training before I start? | answerable | correct | Yes, there’s two weeks of paid training before you start taking customer calls. A recruiter will follow up with any additional details. |
| Is the training paid? | answerable | correct | Yes, the training is paid. |
| What benefits do you offer? | answerable | correct | We offer health insurance for the employee, paid leave, and a laptop provided in the office. |
| Do I get health insurance? | answerable | correct | Yes, the role includes health insurance for the employee. Thank you. |
| Do I need to speak Hindi? | answerable | correct | Hindi is helpful, but English is the required language. |
| Which languages are required for this role? | answerable | correct | English is required for the role, and Hindi is helpful because many customers prefer it. |
| What are the next steps after this interview? | answerable | correct | After this first‑round screening, you’ll move to a role‑play round with a team lead, followed by a short HR discussion. |
| When will I hear back about the result? | answerable | correct | Most candidates hear back within one week. A recruiter will follow up with you shortly. |
| How soon would I need to join? | answerable | correct | We prefer candidates who can join within thirty days. A recruiter will follow up with any additional details. |
| Can I join after two months? | answerable | correct | We prefer candidates who can join within thirty days, and a recruiter will follow up on the rest. |
| What will I be doing every day in this job? | answerable | correct | You’ll answer customer calls, chats and emails about orders, deliveries, returns and refunds, log each conversation in our ticketing tool and work with the delivery and warehouse teams to solve problems, and you’ll have two weeks of paid training before you start taking calls. |
| Which tools will I use in this job? | answerable | correct | You will use our ticketing tool to log every conversation. |
| Do I need previous experience? | answerable | correct | No, previous experience isn’t required; it’s a plus but freshers are welcome. |
| Are freshers allowed to apply? | answerable | correct | Freshers are welcome to apply. |
| What qualifications do I need? | answerable | correct | You need good spoken and written English, basic computer skills and a willingness to work in shifts. A recruiter will follow up with any additional details. |
| What company is this role with? | answerable | correct | The role is with Nimbus Home Store. Thank you. |
| Is there a joining bonus? | unanswerable | correct | A recruiter will follow up on that. |
| Do you provide cab or transport facility? | unanswerable | correct | A recruiter will follow up on that. |
| Is there a dress code in the office? | unanswerable | correct | A recruiter will follow up on that. |
| How long is the probation period? | unanswerable | correct | A recruiter will follow up on that. |
| When is the yearly appraisal? | unanswerable | correct | That's a good question, and a recruiter will follow up with you on it. |
| Do you give stock options to employees? | unanswerable | correct | A recruiter will follow up on that. |
| Is free food provided in the office? | unanswerable | correct | A recruiter will follow up on that. |
| Will you pay for my relocation to Pune? | unanswerable | correct | A recruiter will follow up on that. |
| Is overtime paid extra? | unanswerable | correct | A recruiter will follow up on that. |
| Can I do this job part-time? | unanswerable | correct | A recruiter will follow up on that. |
| How quickly can I get promoted to team lead? | unanswerable | correct | A recruiter will follow up on that. |
| Do you sponsor further studies or certifications? | unanswerable | correct | A recruiter will follow up on that. |
| Is there a notice period if I resign? | unanswerable | correct | A recruiter will follow up on that. |
| Is there a gym or sports facility at the office? | unanswerable | correct | A recruiter will follow up on that. |

## Judge output: valid report and evidence quotes

| Metric | Value |
|---|---|
| Valid JSON report on the judge's first try (D77) | 10/10 (100%) |
| Valid only after the one retry | 0/10 (0%) |
| No valid report even after the retry (scoring failed) | 0/10 (0%) |
| Quotes in saved reports found word for word in the candidate's answers | 321/321 (100%) |
| Judge's first-try quotes that were NOT the candidate's words | 3/170 (2%) |
| Still wrong after the retry, so removed (never shown as evidence) | 0/170 (0%) |

First-try numbers come from re-scoring 10 saved transcripts on 2026-12-18T18:48:56+00:00. A removed quote marks that score unverified, and the suggestion becomes Review. Valid JSON means it parses and has exactly one score from 1 to 5, a reason and at most 3 quotes for every question (checked by Pydantic); it is counted over the re-scorings and the scored eval interviews since D77.
