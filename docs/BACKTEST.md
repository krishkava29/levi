# Backtest: would Levi have found them first?

The backtest replays history. It takes companies that private equity firms bought, rewinds to
18 months before each deal, rebuilds what the public internet showed about them on that day, and
scores them blind. If bought companies outscore similar companies that were not bought, Levi's
signals predict deals. If not, the report shows which signals to reweight.

## Run it

```bash
levi backtest-template data/backtest/deals.csv   # empty deal set with instructions
# fill in the rows, then:
levi backtest data/backtest/deals.csv --thesis multi-site-services --out backtest_out
```

Options: `--lookback-months 18` (how far before the deal to look), `--max-review-pages 15`
(SerpAPI pages per company when counting reviews back), `--offline` (use only hand-entered
`sig_` columns, no network), `--allow-ai-signals` (include hand-checked AI-tier values).

A ready deal set of 59 bought companies and 59 controls ships in
`data/backtest/verified/multi_site_home_trades.csv`. Its header says how it was built and what was not checked.

**Time.** The Internet Archive blocks addresses that ask too fast, so Levi waits 4.5 seconds between requests to it.
Expect about 40 seconds per company the first time, or roughly an hour and a half for the full set.
Everything fetched is cached, so you can stop and run the same command again to continue.

**When the archive does not answer**, the company is left out and named in the report. It is never scored as
"no history". After three failures in a row Levi stops asking for the rest of that run.

Output: `backtest_report.md` (verdict, AUC, how many bought companies stood out, which signals
separated the groups, every company with its as-of date) and `backtest_results.json` (all
values, dropped evidence and source notes, for audit).

## The deal set

One row per company.

| Column | Meaning |
| --- | --- |
| `name`, `website`, `city`, `region`, `category` | Who the company is |
| `outcome` | `acquired` (bought by PE) or `control` (similar company, not bought) |
| `event_date` | Deal announcement date; for a control, the date of the deal it is matched to |
| `pair_id` | Optional: the same id on a bought company and its control |
| `acquirer`, `source_url` | Who bought it and where the deal is confirmed |
| `sig_<signal_id>` | Optional hand-entered value, using only evidence dated before the as-of date |

Aim for 50 bought companies and 50 controls in one thesis. Pick controls of the same category,
region and rough size, still independent today, so the only systematic difference is the outcome.

## What it can see from the past

| Source | Signal | Needs |
| --- | --- | --- |
| Wayback Machine captures of the website | `site_expansion` (site growth in the year before) | nothing |
| Archived homepage and job board | `open_roles`, `finance_hire` | nothing |
| Rating the company published on its archived homepage | `review_count`, `review_rating` | nothing (many sites publish none) |
| Hacker News stories in the year before | `community_mentions` | nothing |
| Wikipedia article creation date | `wikipedia_page` | nothing |
| Google Trends for the year before | `search_interest_trend` | `SERPAPI_API_KEY` |
| Google reviews counted back from today | `review_count`, `review_velocity`, `review_rating` | `SERPAPI_API_KEY` |

Reviews are counted back: today's total minus every review posted after the as-of date. If the
page limit runs out before reaching the as-of date, the value is reported as unknown, never guessed.

Since v0.2, finding *no* Wikipedia page or *no* community mentions counts as unknown rather than as the worst
score, here and in live scoring. Scores from earlier backtest reports are not directly comparable; rerun them.

## Guarding against leaks from the future

- Every value carries the date of its evidence; anything dated after the as-of date is dropped and listed.
- AI-derived signals are excluded by default: a model trained after the deal may know the company sold.
  Founder ownership and money raised can be hand-entered, since they are checkable public facts for a past date.
- The report also measures how well *data availability alone* separates the groups. If bought companies
  are simply easier to find online, it says so instead of claiming a result.

## Reading the result

- **AUC**: the chance a random bought company outscored a random control. 0.5 is a coin flip;
  0.6 is promising; 0.7 or more is strong. The 95% interval shows how much the sample size limits that.
- **Stood out**: bought companies that scored above 3 in 4 of the controls. This is the pitch line:
  "Levi would have flagged 34 of 50 of these 18 months before the deal."
- **Lift**: how much richer in bought companies the top quarter is than the list as a whole.
- **Signals table**: which signals separated the groups. Use it to set thesis weights, then confirm on a
  fresh deal set, not the one used to tune them.

To let Levi do that step, run `levi calibrate backtest_results.json`. It fits pillar weights, tests them on deals
held out of the fit, and recommends them only when they clearly beat the current weights there.
