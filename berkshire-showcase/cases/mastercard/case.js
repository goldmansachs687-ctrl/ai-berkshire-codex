(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const data = JSON.parse(byId("case-data").textContent);
  const copy = {
    limited: ["LIMITED · 附限制可用", "LIMITED · conditional delivery"],
    publicRecord: ["公开依据", "Public source"],
    modelValue: ["每股价值 · USD", "Value per share · USD"],
    difference: ["相对原基准", "Change vs. base"],
    normalizedUnit: ["每股 DCF 估值（美元）", "DCF value per share (USD)"],
    base: ["原基准", "Original base"],
    stress: ["压力试算", "Stress test"],
    bull: ["多方质询", "Bull challenge"],
    bear: ["空方回应", "Bear response"],
    resolution: ["模型处理", "Model treatment"],
    timeline: ["公开回放时间线", "Public replay timeline"],
    facts: ["组事实核对", "groups of facts checked"],
    recomputations: ["项独立复算通过", "independent recomputations passed"],
    events: ["条原研究事件", "research events recorded"],
    version: ["原研究版本", "Original research version"],
    imageCaption: ["原公开进度截图 · 2026-11-10 20:17:33 HKT", "Original public dashboard · 2026-11-10 20:17:33 HKT"],
    imageAlt: ["历史研究截图，四名研究员已交稿，多空双方正在交换质询", "Historical research dashboard showing four completed research roles and the two debaters exchanging questions"],
    scenarioLabel: ["估值争点", "Valuation sensitivities"],
  };
  let language;
  let scenarioIndex = 0;
  let timelineIndex = 2;
  const text = (key) => copy[key][language === "zh" ? 0 : 1];
  const local = (value) => value[language];
  const dollars = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
  const exactCents = (value) => BigInt(value.replace(".", ""));
  const baseCents = exactCents(data.base_value);
  const money = (cents) => dollars.format(cents / 100n).replace(/\.00$/, "." + (cents % 100n).toString().padStart(2, "0"));

  function element(name, value, className) {
    const node = document.createElement(name);
    if (value !== undefined) node.textContent = value;
    if (className) node.className = className;
    return node;
  }

  function sourceLink(id, external = false) {
    const source = data.sources[id];
    const link = element("a", local(source.title), "source-chip");
    link.href = external ? source.url : "#source-" + id;
    return link;
  }

  function note(title, body, className) {
    const article = element("article", undefined, className);
    article.append(element("h3", title), element("p", body));
    return article;
  }

  function difference(value) {
    const loss = baseCents - exactCents(value);
    const percent = (loss * 10000n + baseCents / 2n) / baseCents;
    return `−${money(loss)} · −${percent / 100n}.${(percent % 100n).toString().padStart(2, "0")}%`;
  }

  function drawValuation(value) {
    const makeSvg = (tag, attrs, label) => {
      const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
      Object.entries(attrs).forEach(([key, val]) => node.setAttribute(key, val));
      if (label !== undefined) node.textContent = label;
      return node;
    };
    const stressCents = exactCents(value);
    const minValue = data.scenarios.reduce((min, item) => {
      const cents = exactCents(item.value);
      return cents < min ? cents : min;
    }, baseCents);
    const start = minValue / 500n * 500n - 500n;
    const end = ((baseCents + 499n) / 500n) * 500n;
    const pixel = (cents) => 35 + Number(cents - start) * 510 / Number(end - start);
    const svg = makeSvg("svg", {viewBox: "0 0 580 100", role: "img", "aria-label": `${text("base")} ${money(baseCents)} · ${text("stress")} ${money(stressCents)}`});
    svg.append(makeSvg("line", {x1: pixel(start), x2: pixel(end), y1: 38, y2: 38, class: "viz-axis"}));
    for (let ticks = start; ticks <= end; ticks += 500n) {
      const x = pixel(ticks);
      svg.append(makeSvg("line", {x1: x, x2: x, y1: 31, y2: 45, class: "viz-grid"}));
      svg.append(makeSvg("text", {x, y: 66, "text-anchor": "middle", class: "viz-tick"}, "$" + ticks / 100n));
    }
    svg.append(makeSvg("line", {x1: pixel(stressCents), x2: pixel(baseCents), y1: 38, y2: 38, class: "viz-range"}));
    for (const [key, cents] of [["base", baseCents], ["stress", stressCents]]) {
      const dot = makeSvg("circle", {cx: pixel(cents), cy: 38, r: 9, class: "viz-" + key});
      dot.append(makeSvg("title", {}, text(key) + " " + money(cents)));
      svg.append(dot);
    }
    svg.append(makeSvg("text", {x: 290, y: 90, "text-anchor": "middle", class: "viz-tick"}, text("normalizedUnit")));
    byId("scenario-viz").replaceChildren(svg);
  }

  function renderScenario() {
    const scenario = data.scenarios[scenarioIndex];
    byId("case-scenario-tabs").querySelectorAll("button").forEach((button, index) => {
      button.setAttribute("aria-pressed", String(index === scenarioIndex));
    });
    const summary = element("div", undefined, "chart-comparison");
    summary.append(
      note(local(scenario.metric), `${scenario.base_assumption} → ${scenario.stress_assumption}`, "scenario-fact"),
      note(text("modelValue"), `${money(baseCents)} → ${money(exactCents(scenario.value))}`, "scenario-fact"),
      note(text("difference"), difference(scenario.value), "scenario-fact scenario-delta")
    );
    byId("scenario-summary").replaceChildren(summary);
    drawValuation(scenario.value);
    const sources = element("div", undefined, "scenario-links");
    sources.append(element("strong", text("publicRecord")), ...scenario.sources.map((id) => sourceLink(id)));
    byId("scenario-debate").replaceChildren(
      note(text("bull"), local(scenario.bull), "debate-box"),
      note(text("bear"), local(scenario.bear), "debate-box"),
      note(text("resolution"), local(scenario.resolution), "debate-box resolution"),
      sources
    );
  }

  function controls(id, items, selected, onSelect, label) {
    const container = byId(id);
    const buttons = items.map((item, index) => {
      const button = element("button", undefined);
      button.type = "button";
      button.dataset[label] = item.id ?? String(index);
      button.setAttribute("aria-pressed", String(index === selected));
      if (item.time) button.append(element("time", item.time), element("span", local(item.title)));
      else button.textContent = local(item.title);
      button.addEventListener("click", () => onSelect(index));
      return button;
    });
    container.replaceChildren(...buttons);
    container.onkeydown = (event) => {
      const active = buttons.indexOf(document.activeElement);
      const moves = {ArrowRight: (active + 1) % buttons.length, ArrowLeft: (active + buttons.length - 1) % buttons.length,
        Home: 0, End: buttons.length - 1};
      if (active < 0 || !Object.hasOwn(moves, event.key)) return;
      event.preventDefault();
      onSelect(moves[event.key]);
      buttons[moves[event.key]].focus();
    };
  }

  function renderTimeline() {
    const step = data.timeline[timelineIndex];
    byId("audit-timeline").querySelectorAll("button").forEach((button, index) => {
      button.setAttribute("aria-pressed", String(index === timelineIndex));
    });
    byId("audit-replay").replaceChildren(
      element("time", step.time + " HKT"),
      element("h3", local(step.title)),
      element("p", local(step.body))
    );
  }

  function renderAudit() {
    byId("audit-timeline").setAttribute("aria-label", text("timeline"));
    controls("audit-timeline", data.timeline, timelineIndex, (index) => {
      timelineIndex = index;
      renderTimeline();
    }, "milestone");
    renderTimeline();
    const counts = ["facts", "recomputations", "events", "version"].map((key) => {
      const node = element("div", undefined, "audit-stat");
      node.append(element("strong", String(data.audit[key])), element("span", text(key)));
      return node;
    });
    const stats = element("div", undefined, "audit-stats");
    stats.append(...counts);
    byId("audit-checks").replaceChildren(stats, note(text("limited"), local(data.audit.decision), "audit-decision"));
  }


  function renderReplay() {
    language = document.documentElement.lang.startsWith("en") ? "en" : "zh";
    byId("case-scenario-tabs").setAttribute("aria-label", text("scenarioLabel"));
    controls("case-scenario-tabs", data.scenarios, scenarioIndex, (index) => {
      scenarioIndex = index;
      renderScenario();
    }, "scenario");
    renderScenario();
    renderAudit();
    const replay = byId("original-replay");
    replay.querySelector("[data-alt]").alt = text("imageAlt");
    replay.querySelector("[data-copy]").textContent = text("imageCaption");
  }
  renderReplay();
  new MutationObserver(renderReplay).observe(document.documentElement, {attributeFilter: ["lang"]});
})();
