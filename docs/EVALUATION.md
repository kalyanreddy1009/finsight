# Assistant evaluation

How well the in-app assistant (`finsight-sft:2b`, a fine-tuned 1.9B-parameter qwen3.5 model at Q8, run
locally through Ollama) answers questions with FinSight's read-only tools.

Measured on 2026-12-24 with the code at `7985ea1`. All ledgers and questions are synthetic.

## Scores

| Set | Questions | Passed | Right tool | Different arguments than expected |
|---|---|---|---|---|
| `base` | 250 | 244 (97.6%) | 250 | 1 |
| `dateshift` (other ledgers and dates) | 250 | 237 (94.8%) | 250 | 0 |
| Both | 500 | **481 (96.2%)** | 500 | 1 |

A pass needs the right tool and arguments, the expected amounts in the answer, and no unsupported figures.
The goal is 95%. The two sets together meet it; `dateshift` alone is one question short.

**These scores are somewhat optimistic.** Some fixes came from reading misses in these same sets. The sealed
set has not been used and will give the unbiased score once the assistant is final.

Intents below 95% over both sets (20 questions each): `monthly_summary` 15, `transactions_by_category` 16,
`transactions_by_account` 18, `tax_summary` 18. Every other intent has at most one miss. With 20 questions
per intent, one miss is 5 points, so these are only a rough guide.

## What changed since the previous run

The same sets scored 469/500 with the code at `9008133` (`base` 237, `dateshift` 232). Since then 14
questions went from fail to pass and 2 from pass to fail.

| Cause | Questions |
|---|---|
| Shop totals: a hint points to `spending_by_merchant` | +5 |
| Zero spending: a ₹0.00 row for a category with no spending | +2 |
| Figure check: supported sums and lists are no longer withheld | +3 |
| Not traced to one fix | +4, -2 |

The last row is within normal variation. The model can answer identical input differently between runs, which
moves a set by about 3 questions, so fixes are judged by the questions whose input or handling they change.

Earlier comparisons on separate question sets:

| Fix | Set | Before | After |
|---|---|---|---|
| Zero spending | 23 zero-spend questions | 13 | 18 |
| Shop totals | 48 shop questions | 45 | 48 |
| All fixes together | 144 unused questions | 136 | 136 |

## The 19 misses, read by hand

| Verdict | `base` | `dateshift` |
|---|---|---|
| The answer is right; the scorer wanted a figure nobody asked for, or rejected a correct extra | 4 | 5 |
| Withheld ("I could not confirm the figures") | 1 | 4 |
| Wrong, incomplete or off the question | 0 | 4 |
| Blank (the app shows an error instead) | 1 | 0 |

The passes were not all read. A search for sentences comparing two amounts found 17, one of them false:
`test-055-monthly_summary-00` (`dateshift`) passed although it calls ₹1,19,249.49 "higher than" ₹1,37,629.24.
So hand reading would move the score in both directions, and the scorer's numbers stay the official ones.

## Known limits

- **Only rupee amounts are checked.** Wrong dates ("due in the next 7 days"), counts and most comparisons in
  words can get through.
- **Correct answers are sometimes withheld**, for example a third of a goal's target, because the check does
  not confirm divisions. If a comparison question gets a wrong difference, the whole answer is withheld even
  when both amounts are right.
- **Long account lists are unreliable.** The model leaves rows out or files them under the wrong category.
- A written sum can mix income and expense rows from one list and still pass.
- "₹2,000 is left" can pass for a budget that is overspent by that amount.
- "All the BESCOM charges" can list other bills.
- ₹0.00 for a category means nothing is filed under it, not that nothing was bought.
- The monthly summary at `/api/v1/ai/insight` uses the same model and has not been scored.

## Repeating the run

From `backend/`, with Ollama running and a dataset whose ledgers have migrations up to `0009`:

```
uv run python scripts/eval_dataset.py --data <dataset>/test_quick.jsonl --models finsight-sft:2b --mode tools --save-all-answers answers.jsonl --out report.md
```

The datasets are kept outside the repository. Ledgers built before migration `0009` must be migrated first,
or `spending_by_merchant` fails on them. The prompt and tool definitions are pinned by hash tests, so the
app and the evaluation cannot drift apart unnoticed.
