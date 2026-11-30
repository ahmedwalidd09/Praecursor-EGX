# Market news

Open **Workspace → News** in the authorized local dashboard, or go to
`/dashboard/news`. Search headlines or disclosed tickers and filter by category
or source. Each result links to its publisher. Times use Africa/Cairo. Arab
Finance supplies an update timestamp for some items but omits the publication
timestamp. The dashboard labels those times as source updates.

The GitHub Actions News workflow runs daily at 06:20, 12:20 and 18:20 UTC,
subject to runner availability. It collects the official EGX homepage and the
Arab Finance Macroeconomy and Finance and Banking RSS feeds (representing **two**
source organizations: Egyptian Exchange for official notices and Arab Finance for
editorial news). It publishes a separate rolling `news.json` release asset of up
to 300 links from the last 30 days. The cloud payload contains official notice
titles, deterministic factual summaries/excerpts grounded in official disclosure
fields and bodies (`extracted_facts` / `official_excerpt`), explicitly identified
symbols, dates, source health, and publisher links with derived topics.

Under Arab Finance's Terms and Conditions ("This service is for personal use only.
It is strictly prohibited to circulate or reproduce all or part of the content"),
Arab Finance headlines are not stored in the public cloud release; instead, the
local dashboard reads matching RSS headlines locally on your device and retains
them in a bounded personal cache (`data/news-local-headlines.json`) alongside the
cloud index. Because the Arab Finance RSS `<description>` mirrors the headline,
editorial items display their personal-use headline (or cloud topic link once out
of local cache) with a direct link to the original article. The CBE page rejected
automated requests during source verification, so central-bank coverage comes
through the enabled feeds.

### Cloud vs. local boundary

| Content | Processed in GitHub Actions (cloud `news.json`) | Processed on this laptop (`NewsFeed`) |
| --- | --- | --- |
| Official EGX notices (`egx`) | Yes — title, Arabic title, deterministic factual summary/excerpt (`extracted_facts` / `official_excerpt`), tickers, timestamps, link | Served from cloud/cached snapshot |
| Arab Finance editorial (`macro`, `banking`) | Link index only — derived topic, category, canonical URL, timestamps (no headline or article text) | Personal-use RSS headline lookup + local bounded retention (`data/news-local-headlines.json`); no cloud editorial summaries |
[EGX](https://beta.egx.com.eg/en) · [Arab Finance RSS](https://www.arabfinance.com/en/RSS/RSSList) · [Publisher terms](https://www.arabfinance.com/en/home/terms)

The local dashboard checks for a newly published index at most once per five
minutes during normal operation. It retains the last cloud snapshot on disk,
reports source-specific failures, and marks a cloud snapshot stale after
14 hours. It retries a failed cloud fetch on the next view request after one
minute. Open the GitHub Actions News workflow and select **Run workflow** to
request an extra cloud refresh.

The collector consolidates repeated canonical source links and preserves
first-seen, last-seen, and observed revision timestamps for the retained
window. Matching financial-results cross-posts link to the official disclosure with attachments. EGX homepage rows cover a partial source window. The News workflow
touches only its own release and runs separately from scanner state, research,
training, and notifications.
