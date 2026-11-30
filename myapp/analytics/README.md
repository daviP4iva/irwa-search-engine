# Web analytics: data collection, storage and dashboard

The data is kept in memory and saved in one JSON file (`data/analytics.json`) after each change.
It is loaded again when the app starts, so nothing is lost with a restart. No database is needed.

## Data model

The tables are flat and linked by ids (A --< B means that one A has many B):

```text
Visitor --< Session --< Search >-- Mission
   |           `------< Click  >-- Search (optional)
   `------< Mission
```

| Table | One row is | Main data |
|---|---|---|
| `visitors` | one browser cookie | first and last time seen |
| `sessions` | one visit | start, last activity, browser, OS, device, country (name and ISO code), city |
| `missions` | one goal of a visitor | start, last search, most repeated word |
| `searches` | one execution of the search | query, words in order, filters, order, algorithm, products shown in order, total found, match type, sub-category, words not found, type of search, speed, AI answer |
| `clicks` | one product opened | product id and name, rank, time, dwell time |

There are 49 fields, including the ids that link the tables. They are all explained in [`models.py`](models.py). Products are in the corpus and are linked by `pid`.
Searches and clicks are the events that we measure; visitors, sessions, missions and products describe them.
Times are in UTC (the date, hour and weekday can be obtained from them). `null` means that there is
no value or it is not known, never 0.

We only store what we use. Some data is not stored because it can be obtained in another way:

- **Type of click:** it is known from `search_id` and `rank`. With both, it was in the list of results. With a search
  but no rank, it was in the AI summary, because the user did not click on a position of the list. Without a search, it
  was a direct link (or a search that is not known).
- **Bots and reloads:** bots that identify themselves are not recorded, and the repeated click of a page reload is
  removed. This way, it is not necessary to mark them and remove them later.
- **Processed words:** they are calculated from the query with the preprocessing of the engine.

There is no table of HTTP requests and the page views are not stored, because the project is about search. What we lose is
the pages per session, the first page, the visits to the home page, the errors and the response time of each page.

## Definitions

- **Visitor:** a random id in a cookie that lasts one year. The same person in two browsers counts as two visitors.
- **Session:** ends after **more than 30 minutes** without activity. Activity is opening a page, or clicking on
  the original website from the list of results. The dashboard, static files and time measurements do not count.
- **Search action:** compared with the latest search with the same text in the session:
  - `new_query`: there is none.
  - `filter_change`: the filters, order or algorithm are different.
  - `repeat`: everything is the same. "Back to results" and reloads run the search again, so they are repeats.
    We cannot distinguish them from typing the same query again.

  `root_search_id` is the first search of the chain. Use it to avoid counting the same search several times.
- **Mission:** related searches of a visitor, in one or several sessions. A search is compared with all the
  searches of the missions active in the last 30 days. The terms need a Jaccard overlap of at least 0.25 and the
  results the same main sub-category. If a search has no results, the overlap must be at least 0.5.
  Generic words like "women" are ignored if there are others. The limits were chosen by us, not tuned, and
  synonyms are not detected. See [`missions.py`](missions.py).
- **Mission word:** the most repeated word, only used as a label. If there is a tie, the latest one.
- **Rank:** position of the product in the results saved for that search. The rank in the URL is not used.
- **Click:** opening a details page, or the original website from the list of results. Going from the details page to
  the original website is not recorded, because the product already has a click.
- **Reload:** if a details page is loaded again (also by changing the ranking in it), the browser asks to remove the new
  click. The server only does it if there is an earlier click of the same visitor, product and search, and the new one
  has no dwell time. If the message does not arrive, the repeated click is kept. It can also
  be kept after Back or Forward if the browser blocks the storage of the page, to avoid removing a real click.
- **Dwell time:** from opening the details page until coming back to the results of the same search. It does not
  include the time to load the results. It is `null` if the visitor does not come back, opens the product in
  another tab or in the original website, or takes more than 30 minutes.
- **Bounce:** a session with at most 10 seconds, no search and no product click. It is based on Google Analytics 4,
  which also uses the number of pages, but we do not store it.

## Dashboard

Open [http://localhost:8088/dashboard](http://localhost:8088/dashboard), or use the link at the bottom of every page.
It is calculated again each time the page is loaded. Each chart has its explanation, how it is calculated, its
limitations and a table with the exact values. The charts and the map need an internet connection (Chart.js and
jsVectorMap are loaded from a CDN, with a fixed version and an integrity check). Without it, the tables are still shown.

| Section | Content |
|---|---|
| Overview | visitors, sessions, searches, query CTR, searches without results, median dwell time |
| Search quality | algorithm comparison, CTR by position, result of the searches, dwell time |
| What people want | most searched words, most clicked products, queries by mission |
| How people use the website | searches per session, bounce rate, filters, hours, devices and browsers |
| Searches by country | map with the most searched word, and the top 5 of the selected country |

If there is no data to calculate a value, a dash is shown instead of 0.

**Simulated and real data.** The dashboard opens with the simulated visits of
[`data/demo_analytics.json`](../../data/demo_analytics.json), and all its titles say "(simulated data)". The **Real data** button
(`/dashboard?data=real`) shows the data of `analytics.json`. The page shows one or the other: the simulated visits are
only read, and they are never added to the real ones. The only exception is the map, explained below.

The file is created with `python -m scripts.generate_demo_data`, always with the same result. The searches are run with the real
search engine, but the visitors, queries, search times, clicks and dwell times are invented. All the algorithms have the same rules for the
clicks (including position bias), so **the differences between their MRR are random and do not say which one is
better**. To disable the simulated visits, delete the file and restart the app: the dashboard will open with the real data.

**One search is not one row.** The engine runs again with every filter change, reload or return to the results, so
the rows are joined before counting (see [`grouping.py`](grouping.py)):

- **Search:** rows with the same `root_search_id`. Used in all the metrics about the users.
- **List of results:** rows that also have the same algorithm, order and filters, so they show the same products.
  Used to compare the algorithms and for the CTR by position.

**Algorithm comparison.** The main metric is the **MRR**: the average of `1 / rank of the first click`, with 0 for the
searches without clicks. We do not use only the average position of the clicks, because it ignores those searches:
an algorithm with one click on the first result and nine searches without clicks would have a perfect
position (1.0), but its MRR is 0.10. Only lists sorted by relevance are used, because the order by price or
rating replaces the order of the algorithm. Clicks in the AI summary do not count, because the summary can recommend
a product in any position. A search with only AI clicks scores 0, and the table shows how many there are. With fewer than
30 searches, a small sample warning is shown. The limit is only a guide: it does not mean that the
difference between two algorithms is statistically significant.

This is **not a controlled experiment**. Users choose the algorithm, some click more than others, and position bias
affects all the results. An A/B test or interleaving would be better. To make the comparison fairer, give
the same kind of tasks to all the users, with different queries for each algorithm, and change the order of the
algorithms.

**Map: proof of concept with simulated data.** We do not have visitors from several countries, so we invented the
searches of [`data/demo_map_searches.json`](../../data/demo_map_searches.json) to show how the map works. The page
says clearly that they are simulated. They are only used in the map, also in the real data view if there are not enough real visitors: they are never saved in
`analytics.json`, and they do not change any other number. **They are not results, so no conclusions can be made from them.**

The simulated searches use the same calculation as the real ones (see [`country_metrics.py`](country_metrics.py)). Real
data replaces them when at least one country has 3 different visitors. This limit protects privacy: with fewer visitors,
the words could show what one person searched. Real and simulated data are never shown together. Delete the
demo file and restart the app to disable the simulated data. The colours divide the range from 1 to the maximum number
of searches into 4 equal parts.

The code is divided into [`grouping.py`](grouping.py) (prepare the data), [`search_metrics.py`](search_metrics.py),
[`usage_metrics.py`](usage_metrics.py) and [`country_metrics.py`](country_metrics.py) (calculations), and [`dashboard.py`](dashboard.py) (texts, tables and charts).

## Privacy

- The dashboard shows the queries and has no login, so anyone who can open the website can read them. Tell the people
  who use it, and do not publish it on the internet like this.
- There is no limit of requests. Each request without a cookie creates a new visitor, so an automatic program that does not
  say that it is a bot could fill the file with false data. This is another reason not to publish it.
- The cookie only contains the random visitor id and the chosen ranking, not the queries.
- The IP is never stored. It is only used for a moment to find the country and the city. The complete User-Agent
  text is not stored either: only the browser, the OS and the type of device.
- Queries can contain personal information, so `data/analytics.json` is in `.gitignore`. Only share
  a reviewed file, with the permission of the people who used the website.
- Country and city are optional and use a local file, so IPs are not sent to other services. To use them, download a
  GeoIP **city** database in `.mmdb` format (for example GeoLite2 City or DB-IP City Lite), and write its path in
  `GEOIP_DB_PATH` in the `.env` file. Local and private IPs have no location, so on your own computer both
  fields are always `null`. They are found when the session starts and cannot be added later.

## How to use it

1. Run the app as explained in the main README. `data/analytics.json` is created with the first visit.
2. To use another file, change `ANALYTICS_FILE_PATH` in `.env`.
3. To start again without data, stop the app and move or delete the file. Do not edit it while the app is running.
4. If the file is damaged, the app does not start and explains the problem. It never overwrites that file.

Use only one process without threads, as in `python web_app.py`.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest --cov=myapp.analytics
```
