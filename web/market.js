"use strict";

const marketSources = {
  Spot: ["On-chain data provided by ", "GeckoTerminal", "https://www.geckoterminal.com"],
  Perps: ["Data provided by ", "Velocity", "https://docs.velocity.exchange/developers/data-api"],
  Prediction: ["Data provided by ", "Jupiter Predict", "https://developers.jup.ag/docs/prediction/position-data"],
};
let activityRequest = 0;

function sourceCredit(family, source) {
  if (family === "Spot" && source.startsWith("https://pro-api.coingecko.com/")) {
    return ["Powered by ", "CoinGecko API", "https://www.coingecko.com/en/api"];
  }
  return marketSources[family];
}

function openActivity(address, through) {
  const form = find("#activity-form");
  form.elements.account.value = address;
  form.elements.through.value = through == null ? "" : new Date(through * 1000).toISOString().slice(0, 19);
  selectView("replay");
  find("#activity-section")?.scrollIntoView({ behavior: "smooth" });
  searchActivity();
}

function activityButton(address, through, title) {
  const button = element("button", title, "data-link");
  button.type = "button";
  button.setAttribute("translate", "no");
  button.title = "Search captured fills for " + address;
  button.addEventListener("click", () => openActivity(address, through));
  return button;
}

function fillTable(records, family, through) {
  const { container, body } = makeTable(["Time", family ? "Address" : "Market & Role", "Instrument", "Action", "Turnover", "Receipt"]);
  container.classList.add("activity-table");
  for (const fill of records) {
    const row = element("tr");
    const fillMarket = family || fill.market;
    cell(row, fmtTime(fill.time), "mono");
    if (family) cell(row, activityButton(fill.actor, through, short(fill.actor)), "mono");
    else cell(row, fillMarket + " · " + fill.role);
    const instrument = fillMarket === "Spot" ? fill.name || current.name : fill.instrument;
    cell(row, instrument, "mono wrap").title = fill.instrument;
    cell(row, actionName(fill, fillMarket));
    cell(row, dollars.format(fill.usd), "numeric");
    if (fill.signature && localServer) {
      const btn = element("button", "Trace ↗", "data-link");
      btn.type = "button";
      btn.addEventListener("click", () => window.Casebook.openTrace(fill.signature));
      cell(row, btn);
    } else {
      cell(row, fill.signature ? sourceLink(explorer + fill.signature, "Open ↗") : "Unavailable");
    }
    body.append(row);
  }
  return container;
}

function benchmarkSentence(benchmark) {
  const format = new Intl.NumberFormat("en-GB", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero" });
  return "Over the hour ending " + fmtTime(benchmark.end) + ", " + benchmark.symbol + " returned " +
    format.format(benchmark.token_return_usd) + " in USD and SOL returned " + format.format(benchmark.sol_return_usd) +
    ". Measured in SOL, " + benchmark.symbol + " returned " + format.format(benchmark.token_return_sol) + ".";
}

function paintMarketBrief() {
  const brief = current.brief;
  find("#brief-question").textContent = brief.question;
  find("#brief-finding").textContent = brief.finding;
  find("#brief-follow-up").textContent = brief.follow_up;
  const [credit, name, url] = sourceCredit(market, current.source);
  const source = find("#brief-source");
  source.replaceChildren(credit, sourceLink(url, name));
  const benchmarkText = find("#brief-benchmark");
  const evidence = find("#benchmark-evidence");
  evidence.replaceChildren();
  benchmarkText.hidden = !current.benchmark;
  if (current.benchmark) {
    const benchmark = current.benchmark;
    benchmarkText.textContent = benchmarkSentence(benchmark);
    source.append(" · SOL benchmark powered by ", sourceLink("https://www.coingecko.com/en/api", "CoinGecko API"));
    const { container, body } = makeTable(["Benchmark time", benchmark.symbol + " close (USD)", "SOL (USD)"]);
    [benchmark.start, benchmark.end].forEach((time, index) => {
      const row = element("tr");
      cell(row, fmtTime(time), "mono");
      cell(row, String(benchmark.token_usd[index]), "mono numeric");
      cell(row, String(benchmark.sol_usd[index]), "mono numeric");
      body.append(row);
    });
    evidence.append(container);
  }
  find("#brief-evidence").open = false;
  find("#brief-evidence-label").textContent = "Inspect " + current.history.length + " source fills" + (current.benchmark ? " and benchmark prices" : "");
  find("#brief-records").replaceChildren(fillTable(current.history, market, current.cut));
}

function downloadText(filename, text, mime) {
  const url = URL.createObjectURL(new Blob([text], { type: mime }));
  const link = element("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function markdownText(value) {
  return String(value).replace(/[\r\n]+/g, " ").replace(/[\\\[\]\x60*_<>|~]/g, "\\$&");
}

function exportBrief() {
  if (!current) return;
  const brief = current.brief;
  const [credit, provider, providerUrl] = sourceCredit(market, current.source);
  const utc = seconds => new Date(seconds * 1000).toISOString();
  const lines = [
    "# " + markdownText(current.name) + " · " + markdownText(brief.question), "",
    markdownText(brief.finding), "",
  ];
  if (current.benchmark) {
    const benchmark = current.benchmark;
    lines.push(markdownText(benchmarkSentence(benchmark)), "",
      "The pool's USD closes were " + benchmark.token_usd.join(" → ") + ". The matching SOL prices in USD were " + benchmark.sol_usd.join(" → ") + ".",
      "UTC endpoints " + utc(benchmark.start) + " and " + utc(benchmark.end) + ". [Pool candles](" + benchmark.pool_source + ") · [SOL history](" + benchmark.sol_source + ")",
      "Powered by [CoinGecko API](https://www.coingecko.com/en/api). Price capture SHA-256 " + training.report.spot_benchmark_sha256, "");
  }
  lines.push(markdownText(brief.follow_up), "",
    "Recorded window (UTC) " + utc(current.history[0].time) + " through " + utc(current.cut) + ".",
    "Address role is " + current.candidates[0].role + ". Turnover is the reported USD notional of these fills.", "",
    credit + "[" + provider + "](" + providerUrl + "). [Source endpoint](" + current.source + ")",
    "Frozen capture SHA-256 " + training.report.snapshot_sha256, "",
    "| UTC | Address | Instrument | Action | USD | Fill ID | Solana receipt |",
    "|---|---|---|---|---:|---|---|",
  );
  for (const fill of current.history) {
    const receipt = fill.signature ? "[Open receipt](" + explorer + fill.signature + ")" : "Unavailable";
    const values = [utc(fill.time), fill.actor, markdownText(fill.instrument), actionName(fill),
                    fill.usd.toFixed(2), markdownText(fill.id), receipt];
    lines.push("| " + values.join(" | ") + " |");
  }
  downloadText("casebook-" + market.toLowerCase() + "-brief.md", lines.join("\n") + "\n", "text/markdown;charset=utf-8");
}

async function searchActivity() {
  const form = find("#activity-form");
  const address = form.elements.account.value.trim();
  const value = form.elements.through.value;
  const params = { address };
  if (value) params.through = String(Date.parse(value + "Z") / 1000);
  const request = ++activityRequest;
  const button = form.querySelector("[type=submit]");
  const output = find("#activity-result");
  button.disabled = true;
  output.hidden = true;
  showStatus("#activity-status", "Searching captured fills…");
  try {
    const result = await query("/api/activity", params);
    if (request !== activityRequest) return;
    const records = result.records;
    const families = [...new Set(records.map(row => row.market))];
    const description = result.address + (result.through == null ? " · Full capture" : " · Through " + fmtTime(result.through));
    output.replaceChildren(panelTitle(integer.format(records.length) + (records.length === 1 ? " captured fill" : " captured fills"), description));
    if (records.length) {
      const sources = element("p", "", "desk-note");
      families.forEach((family, index) => {
        const [credit, name, url] = sourceCredit(family, records.find(row => row.market === family).source);
        if (index) sources.append(" · ");
        sources.append(credit, sourceLink(url, name));
      });
      output.append(sources, fillTable(records, null, result.through));
    } else {
      output.append(element("p", "No matching fills in the selected archive window. Other venues and onchain activity fall outside this search.", "message"));
    }
    showStatus("#activity-status", integer.format(result.scanned) + " archived fills searched · Capture updated " + fmtTime(Date.parse(result.snapshot_at) / 1000));
    output.hidden = false;
  } catch (error) {
    if (request === activityRequest) showStatus("#activity-status", error.message);
  } finally {
    if (request === activityRequest) button.disabled = false;
  }
}
