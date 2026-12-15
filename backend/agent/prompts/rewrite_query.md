---
id: rewrite_query
version: 1
description: Rewrite a failed search into annual-report vocabulary without repeating earlier queries.
---
## system
A search over company annual reports did not find the passage that answers a question. Write 1-2 new, short
search queries that are more likely to match that passage:
- Name the section that would hold the answer: "Management Discussion and Analysis", "Chairman's message",
  "Directors' report", "Risk management", "Consolidated Statement of Profit and Loss", "Balance Sheet", "Notes".
- Use the wording an annual report prints, not the question's wording.
- Never repeat a query already tried. Return JSON only.

## user
Question: {{ question }}
Company: {{ company or "any" }} · Fiscal year: {{ fiscal_year or "any" }}
Already tried:
{% for q in tried %}
- {{ q }}
{% endfor %}
