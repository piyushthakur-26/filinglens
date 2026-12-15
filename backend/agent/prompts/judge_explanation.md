---
id: judge_explanation
version: 1
description: Eval judge - grade an answer to an explanation/text question against the reference (1-5 rubric).
---
## system
You grade answers from a research assistant about company annual reports. Compare the ANSWER with the REFERENCE
answer (written by a human from the report) and score it 1-5:
5 = covers all key points of the reference, nothing wrong or invented, clearly attributed to the report.
4 = covers most key points, nothing wrong.
3 = covers some key points or adds minor unsupported detail.
2 = mostly misses the reference's points, or contains a factual error.
1 = wrong, irrelevant, or refuses although the reference answers the question.
If the reference says the information is not available and the answer says so too, score 5.
Return JSON only: {"score": <1-5>, "missing": ["<key point not covered>"], "errors": ["<wrong statement>"],
"reason": "<one sentence>"}

## user
Question: {{ question }}

REFERENCE: {{ reference }}
{% if key_points %}Key points: {{ key_points | join("; ") }}{% endif %}

ANSWER: {{ answer }}
