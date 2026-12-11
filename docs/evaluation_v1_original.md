# Evaluation report

IT Ticket Analysis and Resolution Assistant. All data is synthetic.

## Summary

| Question | Result |
| --- | --- |
| Does search find the real duplicates? | A true duplicate is in the top 5 for 96.2% of tickets |
| Are the labels right? | Category 98%, subcategory 95%, assignment group 92%, priority 82% |
| When it recommends a fix, is the fix right? | 56 of 57 recommendations cite a true duplicate (98%) |
| Does every recommendation carry evidence? | Yes. A quote that is not word for word in the cited ticket is dropped |
| Does it ask when the ticket is vague? | 10 of 10 |
| Does it hand off when there is no evidence? | 11 of 20. This is the main weakness, explained below |
| How fast is it? | 11 seconds per ticket on average |

## How it was measured

The data has 1,000 tickets in 200 issue groups of five. Tickets in one group describe
the same problem with the same root cause and resolution, so the group is the answer
key. The group is hidden from the assistant and is only used for scoring.

100 tickets (20 whole groups) are marked restricted. They are never indexed, searched
or shown. That leaves 900 searchable tickets.

**Leave-one-out.** To test a ticket, it is removed from the search and sent in as if
it were new. The assistant is right if it finds the other tickets from the same group.

| Test | Tickets | Uses the LLM | Command |
| --- | --- | --- | --- |
| Retrieval | all 900 | no | `python -m scripts.eval_retrieval` |
| Full assistant | 90 (below) | yes | `python -m scripts.eval_full` |

The full test uses 90 tickets to keep the LLM cost and time small:

- **60 known tickets:** every 15th searchable ticket.
- **20 no-evidence tickets:** one from each restricted group. Their real duplicates are
  not in the index, so the right behaviour is to hand them to a human.
- **10 vague tickets:** short texts such as "system not working".

## 1. Retrieval (FR-02)

| Method | Recall@1 | Recall@5 | Recall@20 | MRR |
| --- | --- | --- | --- | --- |
| BM25 keywords | 62.2% | 86.4% | 96.9% | 0.727 |
| Embeddings | 83.7% | 97.9% | 99.8% | 0.896 |
| Hybrid (used) | 80.2% | 96.2% | 99.7% | 0.871 |

- Recall@k: how often a true duplicate is in the first k results.
- Hybrid combines the two rankings, with embeddings counted twice as much as keywords.
- Embeddings alone score slightly higher than hybrid on this data. Hybrid is kept
  because keywords catch exact error codes and product names, and at 20 results,
  which is what the reranker reads, the two are equal.
- The 2:1 weight was chosen on these same 900 tickets, so it should be re-checked on
  real data.

**Reranking.** After the LLM reranks the 20 candidates, the top result is a true
duplicate for 58 of 60 tickets (97%), up from 80% with search alone.

## 2. Classification (FR-01)

| Label | Correct | Accuracy |
| --- | --- | --- |
| Category | 59 / 60 | 98% |
| Subcategory | 57 / 60 | 95% |
| Assignment group | 55 / 60 | 92% |
| Priority | 49 / 60 | 82% |

Priority is the weakest. It depends on business impact, which the ticket text often
does not state. Confidence is the share of the five nearest tickets with the same
label, so a low-confidence priority is flagged for the analyst.

## 3. Recommendation and evidence (FR-03, FR-04)

Outcomes for the 60 known tickets:

| Outcome | Tickets |
| --- | --- |
| answered | 52 |
| multiple_paths | 5 |
| needs_human_review | 3 |

- 57 of 60 tickets got a recommendation.
- 56 of those 57 (98%) cite at least one true duplicate, so the suggested fix is the
  one that resolved the same issue before.
- Every piece of evidence shown passed a code check: the cited ticket was a strong
  match, and the quote appears word for word in its root cause or resolution.

## 4. Fallback and escalation (FR-05)

| Case | Expected | Result |
| --- | --- | --- |
| 10 vague tickets | needs_clarification | 10 / 10 |
| 20 no-evidence tickets | needs_human_review | 11 / 20 |

**The weakness.** For 9 of the 20 no-evidence tickets the assistant still recommended
a fix. In each case a past ticket about the same application with a similar symptom
scored high enough to pass the gate, but its root cause was different. Example:
"Locked out of Payroll" (true cause: wrong password entered three times) was answered
from a ticket about a stuck Payroll session.

What limits the harm:

- The assistant only recommends. An analyst decides, and sees the cited ticket and
  the quote beside each suggestion.
- The analyst can mark the recommendation incorrect, and that feedback is stored.

What would reduce it: a stricter score threshold (fewer wrong answers, but more
correct tickets handed off), and using stored "incorrect" feedback to lower the score
of tickets that misled before.

## 5. MTTR (FR-09)

Manual baseline, from the 850 resolved tickets (created to resolved):

| Priority | Mean hours |
| --- | --- |
| P1 | 2.6 |
| P2 | 7.9 |
| P3 | 35.6 |
| P4 | 85.8 |
| All | 37.8 |

The assistant returns labels, similar tickets and a cited recommendation in about 11
seconds (slowest 23 seconds).

**Assumption, stated plainly.** The data has no separate diagnosis time, so the
saving cannot be measured directly on this data. The assistant removes the search
and diagnosis part of the work; the fix itself still has to be carried out. In use,
the system records when each ticket was created, when the recommendation was given,
and when the analyst decided, and `mttr_report()` compares these with the manual
baseline per priority. That figure is an estimate until it is run on live tickets.

## Limitations

- The data is synthetic, and duplicates inside a group are closer than real tickets
  would be. Real accuracy will be lower.
- The fusion weight and the gate threshold were chosen on the same data they are
  scored on.
- The full test uses 90 tickets; results can move by a few points on another sample.
- Masking covers emails, phone numbers and employee IDs only.
