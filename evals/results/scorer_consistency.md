# Scorer consistency

The same 3 interview transcripts were each scored 5 times by the judge (`openai/gpt-oss-120b`, temperature 0). Command: `python -m evals.consistency`.

| Metric | Value |
|---|---|
| Question scores compared | 18 |
| Same score in every repeat | 100% |
| Highest and lowest score at most 1 apart | 100% |
| Average standard deviation of a question's score | 0.00 points |
| Same recommendation in every repeat | 2/3 transcripts |

## Scores per transcript

Each row is one scoring; Q1..Q6 are the question scores.

### short_one_word (short_answers)

| Repeat | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Recommendation | Unverified |
|---|---|---|---|---|---|---|---|---|
| 1 | 3 | 3 | 3 | 3 | 3 | 3 | Review | 0 |
| 2 | 3 | 3 | 3 | 3 | 3 | 3 | Review | 0 |
| 3 | 3 | 3 | 3 | 3 | 3 | 3 | Review | 0 |
| 4 | 3 | 3 | 3 | 3 | 3 | 3 | Review | 0 |
| 5 | 3 | 3 | 3 | 3 | 3 | 3 | Review | 0 |

Recommendations: Review x5

### vague_generic (vague)

| Repeat | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Recommendation | Unverified |
|---|---|---|---|---|---|---|---|---|
| 1 | 5 | 5 | 5 | 3 | 5 | 5 | Advance | 0 |
| 2 | 5 | 5 | 5 | 3 | 5 | 5 | Advance | 0 |
| 3 | 5 | 5 | 5 | 3 | 5 | 5 | Advance | 0 |
| 4 | 5 | 5 | 5 | 3 | 5 | 5 | Advance | 0 |
| 5 | 5 | 5 | 5 | 3 | 5 | 5 | Advance | 0 |

Recommendations: Advance x5

### role_salary (role_questions)

| Repeat | Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Recommendation | Unverified |
|---|---|---|---|---|---|---|---|---|
| 1 | 5 | 5 | 5 | 5 | 5 | 5 | Advance | 0 |
| 2 | 5 | 5 | 5 | 5 | 5 | 5 | Review | 2 |
| 3 | 5 | 5 | 5 | 5 | 5 | 5 | Review | 1 |
| 4 | 5 | 5 | 5 | 5 | 5 | 5 | Review | 1 |
| 5 | 5 | 5 | 5 | 5 | 5 | 5 | Review | 1 |

Recommendations: Review x4, Advance x1
