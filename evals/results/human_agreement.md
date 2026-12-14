# AI judge vs human scores

66 answers scored by both the AI judge and a human (blind: the human didn't see the AI's score). Command: `python -m evals.human_agreement compare`.

| Metric | Value |
|---|---|
| Exact agreement | 70% |
| Within one point | 94% |
| Weighted Cohen's kappa (quadratic) | 0.73 |
| Average AI score | 4.74 |
| Average human score | 4.44 |
| Baseline: a judge that always gives 5 | exact 68%, within one 88% |

Kappa: 1 = perfect, 0 = no better than chance. Above 0.6 is usually called substantial agreement.

Human scores: 1: 2, 2: 4, 3: 2, 4: 13, 5: 45. These answers come from simulated (AI-played) candidates and most of them are strong, so agreement is only meaningful where it beats the baseline above. Kappa is also less reliable when almost every answer gets the same score.

## Confusion matrix (rows = AI score, columns = human score)

| AI \ Human | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| 1 | 0 | 2 | 0 | 0 | 0 |
| 2 | 0 | 0 | 0 | 0 | 0 |
| 3 | 2 | 2 | 0 | 0 | 0 |
| 4 | 0 | 0 | 0 | 1 | 0 |
| 5 | 0 | 0 | 2 | 12 | 45 |

## Answers where AI and human differ by 2 or more

- repeat_follow_up Q2: AI 5, human 3
- repeat_follow_up Q6: AI 5, human 3
- short_one_word Q5: AI 3, human 1
- short_one_word Q6: AI 3, human 1
