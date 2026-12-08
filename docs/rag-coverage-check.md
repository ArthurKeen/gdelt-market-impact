# Does the news say who gets hit, how much, and when?

**Run 2026-12-07.** `python scripts/rag_coverage_check.py --out docs/rag-coverage-check.json`
(full output in [rag-coverage-check.json](rag-coverage-check.json)). Exploratory, not
one of the pre-registered hypotheses, but the decision rule below was written into
the script before the first run.

## Why

A common claim, and the opening line of the author's write-up of this project, is
"Standard RAG retrieves what happened in the news. It completely misses who gets hit
downstream." Nothing in the project had tested that. Before building a RAG-versus-graph comparison, this checks the
premise: how much of the downstream context does the news itself carry, the text a
retriever would hand to a model?

## Method

- **Source:** GDELT 2.0's Global Knowledge Graph, every article in GDELT's
  15-minute feed for the event's days (96 files a day, none missing). Not this
  project's corpus, which keeps only events between eleven countries and so could
  never surface Japan.
- **Coverage of an event:** articles whose URL, locations, persons, organisations
  or names match the event's terms (Abqaiq/Khurais; Houthi plus Red Sea shipping;
  Aramco plus Jeddah or the pipeline; Ras Tanura; any of H5's facilities).
- **Measures, as a share of that coverage:**

  | measure | counts an article that |
  |---|---|
  | importer | names Japan, South Korea, China, India or Taiwan among its locations |
  | company | names a downstream refiner or chipmaker (ENEOS, SK Innovation, Sinopec, Reliance, TSMC, …) |
  | volume | states an amount in barrels |
  | time | states an amount in days, weeks or months |
  | chain | does importer, volume and time in the same article |

**Decision rule (written before the run):** 30% or more of Abqaiq coverage naming
an importer makes "completely misses who gets hit" false for headline events; the
smaller facility days staying under 10% keeps the "who" claim for events nobody
has written the downstream story about; under 20% of coverage carrying both a
volume and a duration keeps the "how much / when" argument.

## Results

| event | articles | importer | company | volume | time | volume + time | chain | importer, any article that day |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Abqaiq/Khurais, 14–16 Sep 2019 (headline) | 8,885 | 21.3% | 9.2% | 74.1% | 7.0% | 4.4% | **2.2%** | 13.0% |
| Red Sea transits paused, 15–17 Dec 2023 (headline) | 1,831 | 28.7% | 0.0% | 0.5% | 22.3% | 0.3% | 0.1% | 12.6% |
| H5's busiest facility days, 7–8 Mar 2026 (headline) | 1,534 | 38.3% | 1.9% | 41.6% | 7.4% | 1.4% | 1.1% | 15.4% |
| East-West pipeline, 14–15 May 2019 | 969 | 31.3% | 23.1% | 56.3% | 0.2% | 0.0% | 0.0% | 13.1% |
| Ras Tanura, 7–8 Mar 2021 | 358 | 25.1% | 5.3% | 57.0% | 16.8% | 8.7% | 5.9% | 14.3% |
| Jeddah station, 23–24 Nov 2020 | 328 | 6.4% | 0.3% | 40.9% | 20.7% | 17.4% | 3.0% | 14.2% |
| Jeddah depot, 25–26 Mar 2022 | 461 | 4.8% | 13.4% | 19.1% | 7.6% | 3.0% | 2.4% | 12.6% |

Which importer, as a share of each event's coverage:

| event | Japan | South Korea | China | India | Taiwan |
|---|---:|---:|---:|---:|---:|
| Abqaiq 2019 | 7.3% | 3.3% | 9.5% | 12.7% | 0.6% |
| Red Sea 2023 | 0.9% | 0.1% | 1.9% | 27.0% | 0.2% |
| Facility days 2026 | 1.5% | 1.2% | 6.1% | 34.7% | 0.1% |
| Pipeline 2019 | 0.3% | 0.3% | 4.9% | 26.6% | 0.0% |
| Ras Tanura 2021 | 3.1% | 0.8% | 20.1% | 11.7% | 0.6% |
| Jeddah 2020 | 0.9% | 0.0% | 5.5% | 0.0% | 0.0% |
| Jeddah 2022 | 1.1% | 0.0% | 4.1% | 1.5% | 0.0% |

## What it says

- **"Who", headline events: the claim survives the rule, but not the word
  "completely".** 21.3% of Abqaiq coverage names an importer, under the 30% line,
  yet above the 13% of an ordinary article. The 2026 coverage reaches 38%.
- **"Who", smaller events: mixed.** Both Jeddah attacks sit under 10%, below even
  ordinary news; the pipeline and Ras Tanura coverage sit at 25–31%.
- **"How much / when": holds everywhere.** At most 17.4% of an event's coverage
  states both a volume and a duration, and at most 5.9% connects an importer, a
  volume and a duration in one article: 2.2% for Abqaiq.
- **The countries named are not the ones most exposed.** India is 27–35% of
  coverage in three events; Japan, which took 95% of its crude from the Middle
  East in every month of 2024, is 7.3% of Abqaiq coverage and at most 3.1%
  elsewhere. A retriever inherits whatever the coverage emphasises.

So the defensible version of the hook is about quantities and timing: the news
gives the volume of oil at risk (74% of Abqaiq articles) but almost never ties it
to who depends on it and how soon.

## Can the text be fetched?

**Run 2026-12-07.** `python scripts/rag_link_rot.py --out docs/rag-link-rot.json
--details docs/rag-link-rot-urls.json` (summary in [rag-link-rot.json](rag-link-rot.json);
the per-link results are third-party URLs and stay with the working repository). GDELT keeps links and
extracted fields, not article text, so a text-retrieval arm has to fetch the
articles. A seeded random sample of each event's coverage links, one GET each:

| event | links | sampled | usable | thin | moved | blocked | gone | error |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Abqaiq, 2019 | 8,885 | 300 | **38.3%** | 0.7% | 3.7% | 25.0% | 25.7% | 6.7% |
| Jeddah depot, 2022 | 461 | 150 | **43.3%** | 0.7% | 12.0% | 18.7% | 19.3% | 6.0% |
| Red Sea, 2023 | 1,831 | 150 | **61.3%** | 0.7% | 4.7% | 20.0% | 10.0% | 3.3% |

*Usable:* HTTP 200, the page still names the event, at least 1,500 characters of
text. *Blocked:* 401/403/429/451. *Gone:* 404/410. *Error* includes 402 (payment
required: 9 of the Abqaiq 300) and network failures.

- **Enough survives for a corpus.** 38% of Abqaiq coverage is about 3,400
  articles; the 115 usable pages in the sample come from 106 sites.
- **Age is the main loss.** "Gone" falls from 26% (2019) to 10% (2023).
- **Some losses are recoverable.** 21 of the Abqaiq 300 were rate-limited (429),
  which a slower crawl that retries would mostly recover: a realistic ceiling is
  about 45%. The requests sent a browser user-agent, so a self-identifying crawler
  would see more blocks.
- **Wire services block.** Reuters is the largest blocked source for Abqaiq
  (10 of 75 blocked, across three Reuters domains), with the New York Times and Investing.com also refusing.

**Is what survives representative?** GKG fields exist for every article, dead or
alive, so the usable pages can be compared with the whole coverage:

| event | set | n | importer | company | volume | time | chain |
|---|---|---:|---:|---:|---:|---:|---:|
| Abqaiq | all coverage | 8,885 | 21.3% | 9.2% | 74.1% | 7.0% | 2.2% |
| | usable in sample | 115 | 19.1% | 4.3% | 80.0% | 4.3% | 0.0% |
| | lost in sample | 185 | 23.8% | 5.9% | 69.2% | 5.4% | 3.2% |
| Jeddah 2022 | all coverage | 461 | 4.8% | 13.5% | 19.1% | 7.6% | 2.4% |
| | usable in sample | 65 | 4.6% | 21.5% | 10.8% | 3.1% | 3.1% |
| | lost in sample | 85 | 7.1% | 4.7% | 31.8% | 10.6% | 3.5% |
| Red Sea | all coverage | 1,831 | 28.7% | 0.0% | 0.5% | 22.3% | 0.1% |
| | usable in sample | 92 | 33.7% | 0.0% | 0.0% | 29.3% | 0.0% |
| | lost in sample | 58 | 31.0% | 0.0% | 0.0% | 15.5% | 0.0% |

**No consistent bias at this sample size.** For Abqaiq the usable pages name an
importer about as often as the whole coverage (19% against 21%) and give a volume
slightly more often (80% against 74%); a difference of about one standard error.
The other events move in different directions (Jeddah's survivors give a volume
less often, the Red Sea's a duration more often), which looks like noise rather
than a direction. The rare measure cannot be checked: 2.2% of 115 pages is two or
three articles, and none turned up. So public text would give a RAG arm roughly
the same context the whole coverage carries, as far as GKG can see; whether the
wire stories it loses carry more of it is a question about text GKG does not
measure.

**What this settles for the RAG-vs-graph test.** Text is not the blocker: a RAG
arm can be built from public links for these events, from a few hundred to a few
thousand articles each, and should be described as public-web RAG, not as RAG on
a licensed feed. The blocker is the answer key: prices do not show downstream
importers moving on the day (H1–H5), so scoring needs physical data on who
received less oil, and when.

## Limits

- **Upper bounds.** A mention counts even when it is "Japan condemned the attack";
  the "time" measure counts any number of days, weeks or months, not only
  stockpiles or transit times.
- **Barrels is the wrong unit for the Red Sea**, which is container shipping; its
  0.5% volume figure says nothing about the context that coverage carried.
- **The fetch sample is small.** 115 usable Abqaiq pages measure the common
  shares to about ±4 points and cannot measure a 2% share at all.
- **This measures the news, not a RAG system.** It says what a text retriever
  could at best hand a model. Whether graph retrieval does better on the same
  events is still the untested comparison: a text-only arm and a graph arm, scored
  against assets that moved beyond three standard deviations and the published
  dependency figures, with the predictions committed first, like
  [H1–H4](exposure-hypotheses.md) and [H5](exposure-hypotheses-h5.md).
