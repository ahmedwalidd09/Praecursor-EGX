(() => {
  const get = (id) => document.getElementById("news-" + id);
  const search = get("search"), category = get("category"), source = get("source");
  const list = get("items"), more = get("more"), refresh = get("refresh");
  const formatter = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Cairo", dateStyle: "medium", timeStyle: "short",
  });
  const PAGE_SIZE = 24;
  let data = null;
  let limit = PAGE_SIZE;

  const SUMMARY_LABELS = {
    extracted_facts: "Extracted official facts",
    official_excerpt: "Official notice excerpt",
    personal_rss_excerpt: "Personal RSS excerpt",
    personal_rss_headline: "Local personal-use RSS headline · open publisher link for full article",
    cloud_topic_index: "Cloud topic link · editorial headline outside local RSS window",
  };

  function element(tag, content, className) {
    const node = document.createElement(tag);
    if (content) node.textContent = content;
    if (className) node.className = className;
    return node;
  }

  function safeLink(item) {
    try {
      const url = new URL(item.url);
      const host = item.source === "egx" ? "beta.egx.com.eg" : "www.arabfinance.com";
      if (url.protocol === "https:" && url.host === host && !url.username && !url.password) return url.href;
    } catch {}
    return null;
  }

  function renderItems() {
    if (!data) return;
    const needle = search.value.trim().toLowerCase();
    const matches = data.items.filter((item) => {
      const terms = [
        item.title, item.title_ar, item.summary, item.summary_ar,
        item.organization, item.category, ...item.symbols,
      ].filter(Boolean).join(" ").toLowerCase();
      return terms.includes(needle) && (!source.value || item.source === source.value)
        && (!category.value || item.category === category.value);
    });
    const append = document.createDocumentFragment();
    for (const item of matches.slice(0, limit)) {
      const row = element("li", null, "news-row");
      const date = item.published_at || item.source_updated_at;
      const time = element(date ? "time" : "span", date ? formatter.format(new Date(date)) : "Date unavailable", "news-time");
      if (date) time.dateTime = date;
      if (!item.published_at && item.source_updated_at) time.append(" · source update");
      const content = element("div");
      const publisher = data.sources[item.source]?.label || item.source;
      const kindLabel = item.source_kind === "official_disclosure" ? "Official notice" : "Editorial news";
      content.append(element("div", publisher + " · " + kindLabel, "news-publisher"));
      const heading = element("h3");
      const href = safeLink(item);
      const title = element(href ? "a" : "span", item.title);
      title.dir = "auto";
      if (href) {
        title.href = href;
        title.target = "_blank";
        title.rel = "noopener noreferrer";
      }
      heading.append(title);
      content.append(heading);
      if (item.title_ar && item.title_ar !== item.title) {
        const arabic = element("p", item.title_ar, "news-translation");
        arabic.lang = "ar";
        arabic.dir = "rtl";
        content.append(arabic);
      }
      const label = SUMMARY_LABELS[item.summary_kind];
      if (item.summary) {
        const box = element("div", null, "news-summary-box");
        if (label) box.append(element("span", label, "news-summary-label"));
        const body = element("p", item.summary, "news-summary");
        body.dir = "auto";
        box.append(body);
        content.append(box);
      } else if (label) {
        content.append(element("p", label, "news-summary-label"));
      }
      if (item.summary_ar) {
        const arSummary = element("p", item.summary_ar, "news-translation");
        arSummary.lang = "ar";
        arSummary.dir = "rtl";
        content.append(arSummary);
      }
      const tags = element("ul", null, "news-tags");
      for (const tag of [item.category, ...item.symbols]) tags.append(element("li", tag));
      content.append(tags);
      const details = element("details", null, "news-meta");
      details.append(element("summary", "Provenance & timestamps"));
      const meta = [];
      if (item.first_seen_at) meta.push("First seen " + formatter.format(new Date(item.first_seen_at)));
      if (item.last_seen_at) meta.push("Last checked " + formatter.format(new Date(item.last_seen_at)));
      if (item.revised_at) meta.push("Revised " + formatter.format(new Date(item.revised_at)));
      details.append(element("p", meta.join(" · "), "small muted"));
      content.append(details);
      row.append(time, content);
      append.append(row);
    }
    list.replaceChildren(append);
    get("count").textContent = matches.length
      ? "Showing " + Math.min(limit, matches.length) + " of " + matches.length
      : data.status === "unavailable" ? "" : "No items match these filters.";
    more.classList.toggle("hidden", matches.length <= limit);
  }

  function options(select, entries) {
    const selection = select.value;
    select.replaceChildren(select.options[0], ...entries.map(([value, label]) => new Option(label, value)));
    if (entries.some(([value]) => value === selection)) select.value = selection;
  }

  function render() {
    const status = get("status");
    const stamp = data.generated_at && formatter.format(new Date(data.generated_at));
    const failed = Object.values(data.sources).some((feed) => feed.status === "unavailable");
    const orgCount = (data.organizations || []).length;
    const orgText = orgCount ? " · " + orgCount + (orgCount === 1 ? " organization active" : " organizations active") : "";
    status.classList.toggle("good", data.status === "ok" && !failed);
    if (data.status === "unavailable") status.textContent = "News is temporarily unavailable. Try refreshing in a minute.";
    else if (data.status === "stale") status.textContent = "Stale index · last cloud refresh " + stamp + orgText;
    else if (data.status === "cached") status.textContent = "Showing a saved index · last cloud refresh " + stamp + orgText;
    else status.textContent = "Cloud index refreshed " + stamp + orgText + (failed ? " · some sources unavailable" : "");

    const feeds = Object.entries(data.sources);
    const categories = [...new Set(data.items.map((item) => item.category))].sort();
    options(category, categories.map((value) => [value, value]));
    options(source, feeds.map(([id, feed]) => [id, feed.label]));
    get("feeds").replaceChildren(...feeds.map(([, feed]) => {
      const row = element("li");
      const observed = feed.last_success_at
        ? formatter.format(new Date(feed.last_success_at)) : "No successful check";
      const feedStatus = feed.status === "ok" ? "Last successful check" : "Unavailable · last successful check";
      row.append(element("strong", feed.label), element("span", feed.last_success_at ? feedStatus + " " + observed : observed));
      return row;
    }));
    renderItems();
  }

  async function load() {
    refresh.disabled = true;
    refresh.setAttribute("aria-busy", "true");
    try {
      const response = await fetch("/api/news", {cache: "no-store", signal: AbortSignal.timeout(40000)});
      if (!response.ok) throw new Error("News request failed");
      data = await response.json();
      render();
    } catch {
      get("status").textContent = data ? "Refresh failed. Showing the previous view." : "News is temporarily unavailable.";
      get("status").classList.remove("good");
    } finally {
      refresh.disabled = false;
      refresh.removeAttribute("aria-busy");
    }
  }

  for (const control of [search, category, source]) {
    control.addEventListener(control === search ? "input" : "change", () => {
      limit = PAGE_SIZE;
      renderItems();
    });
  }
  more.addEventListener("click", () => {
    const priorLimit = limit;
    limit += PAGE_SIZE;
    renderItems();
    list.children[priorLimit]?.querySelector("a")?.focus();
  });
  refresh.addEventListener("click", load);
  load();
})();
