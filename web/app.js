"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("ask-form");
const input = byId("question");
const jurisdictionInput = byId("jurisdiction");
const initialPlaceholder = input.placeholder;
const submit = byId("submit");
const reset = byId("reset");
const message = byId("ask-message");
const latest = byId("latest");
const past = byId("past");
const pastList = byId("past-list");
const examples = byId("examples");
const qaView = byId("qa-view");
const qaNav = byId("qa-nav");
const manualNav = byId("manual-nav");
const manualView = byId("manual-view");
const manualHeading = byId("manual-heading");
const manualSearch = byId("manual-search");
const manualQuery = byId("manual-query");
const manualClear = byId("manual-clear");
const manualStatus = byId("manual-status");
const manualContent = byId("manual-content");
const manualTitle = "조상땅찾기 매뉴얼";
const documents = new Map();
const history = [];
let busy = false;
let manualRequest;
let qaPosition;
let decisionOriginalCount = 0;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function pdfLink(value) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value, window.location.origin);
    if (url.origin === window.location.origin && url.pathname.startsWith("/pdf/")) {
      return url.href;
    }
  } catch {
    // A citation can still display its document and page when its URL is missing.
  }
  return "";
}

function officialLink(value, allowedHost) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && allowedHost(url.hostname) && !url.username && !url.password && !url.port) {
      return url.href;
    }
  } catch {
    // Unavailable or malformed links still leave the quoted text visible.
  }
  return "";
}

function officialLawLink(value) {
  return officialLink(value, (host) => host === "law.go.kr" || host.endsWith(".law.go.kr"));
}

const decisionDomains = ["law.go.kr", "scourt.go.kr", "ccourt.go.kr", "molit.go.kr", "acrc.go.kr", "epeople.go.kr", "taxlaw.nts.go.kr"];

function officialDecisionLink(value) {
  return officialLink(value, (host) => decisionDomains.some((domain) => host === domain || host.endsWith("." + domain)));
}

function setLink(link, href) {
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
}

function manualRecordId(id) {
  return typeof id === "string" && /^ancestor-[a-z0-9-]+$/.test(id);
}

function manualHref(id) {
  return id ? "#manual/" + encodeURIComponent(id) : "#manual";
}

async function loadDocuments() {
  const container = byId("documents");
  container.replaceChildren(element("p", "library-state", "자료 목록을 불러오는 중입니다."));
  try {
    const response = await fetch("/api/status");
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (!Array.isArray(result.documents)) throw new Error();
    byId("hosted-notice").hidden = result.mode !== "hosted";
    const hasManual = result.documents.some((doc) => doc.id === "ancestor");
    manualNav.hidden = !hasManual;
    documents.clear();
    container.replaceChildren();
    byId("document-count").textContent = String(result.documents.length) + "권";
    if (!result.documents.length) {
      container.append(element("p", "library-state", "등록된 자료가 없습니다."));
    }
    for (const doc of result.documents) {
      documents.set(doc.id, doc.title);
      const isManual = doc.id === "ancestor";
      const entry = element(isManual || doc.available !== false ? "a" : "div", "document");
      if (isManual) {
        entry.href = manualHref();
        entry.setAttribute("aria-label", doc.title + "에서 자료 찾기");
      } else if (doc.available !== false) {
        setLink(entry, "/pdf/" + encodeURIComponent(doc.id) + "#page=1");
        entry.setAttribute("aria-label", doc.title + " 원본 PDF 열기 (새 창)");
      }
      const icon = element("span", "book");
      icon.setAttribute("aria-hidden", "true");
      const label = element("span");
      const meta = [];
      if (Number.isInteger(doc.pages)) meta.push(doc.pages.toLocaleString("ko-KR") + "쪽");
      if (Number.isInteger(doc.records)) meta.push("검색 항목 " + doc.records.toLocaleString("ko-KR") + "건");
      if (isManual) meta.push("목차 · 찾기");
      else if (doc.available === false) meta.push(result.mode === "hosted" ? "원본 PDF는 로컬에서 열람" : "원본 PDF 위치 확인 필요");
      label.append(element("span", "doc-title", doc.title), element("span", "doc-meta", meta.join(" · ")));
      entry.append(icon, label);
      container.append(entry);
    }
  } catch {
    const state = element("div", "library-state", "자료 목록을 불러오지 못했습니다. ");
    const retry = element("button", "retry", "다시 불러오기");
    retry.type = "button";
    retry.addEventListener("click", loadDocuments);
    state.append(retry);
    container.replaceChildren(state);
  }
}

function pageRange(source) {
  if (!source.page) return "";
  const end = Number(source.end_page) > Number(source.page) ? "–" + source.end_page : "";
  return "PDF " + source.page + end + "쪽";
}

function printedPage(source) {
  if (!source.printed) return "";
  return "책자 " + source.printed + (/쪽$/.test(source.printed) ? "" : "쪽");
}

function renderManualCatalog(data, query) {
  const groups = new Map();
  let count = 0;
  for (const record of data.records) {
    if (!record || !manualRecordId(record.id)) continue;
    const section = record.section || "기타";
    const group = /^붙임\s*5(?:\D|$)/.test(section) ? "붙임 5. 조상땅찾기 Q&A" : section;
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(record);
    count += 1;
  }
  manualStatus.textContent = query ? "검색 결과 " + count + "건" : "목차 · " + count + "건";
  if (!count) {
    manualContent.append(element("p", "manual-empty", "검색 결과가 없습니다. 다른 검색어로 찾아보세요."));
    return;
  }
  for (const [label, records] of groups) {
    const section = element("section", "manual-group");
    const list = element("ul", "manual-list");
    section.append(element("h2", "", label), list);
    for (const record of records) {
      const item = element("li");
      const link = element("a", "manual-item");
      const pages = printedPage(record) || pageRange(record);
      link.href = manualHref(record.id);
      link.append(element("span", "", record.title || "매뉴얼 항목"), element("span", "source-meta", pages));
      item.append(link);
      list.append(item);
    }
    manualContent.append(section);
  }
}

function renderManualRecord(record) {
  const article = element("article", "manual-article");
  const body = typeof record.body === "string" ? record.body.trim() : "";
  const answer = typeof record.answer === "string" ? record.answer.trim() : "";
  const meta = [record.section, record.kind, printedPage(record), pageRange(record)].filter(Boolean);
  article.append(element("p", "source-meta", meta.join(" · ")));
  if (answer && answer !== body) {
    article.append(element("h2", "", "정리 내용"), element("p", "manual-text", answer));
  }
  if (body) {
    if (answer && answer !== body) article.append(element("h2", "", "수록 내용"));
    article.append(element("p", "manual-text", body));
  } else if (!answer) {
    article.append(element("p", "manual-text", "이 항목에 정리된 본문이 없습니다."));
  }
  const review = textList(record.review, "review-list");
  if (review) article.append(element("h2", "", "검토 내용"), review);
  manualContent.append(article);
}

async function showManualRoute() {
  const hash = window.location.hash;
  const inManual = hash === "#manual" || hash.startsWith("#manual/");
  const activeNav = inManual ? manualNav : qaNav;
  const inactiveNav = inManual ? qaNav : manualNav;
  activeNav.setAttribute("aria-current", "page");
  inactiveNav.removeAttribute("aria-current");
  if (!inManual) {
    if (manualView.hidden) return;
    manualRequest?.abort();
    manualRequest = undefined;
    manualView.hidden = true;
    qaView.hidden = false;
    byId("skip-link").href = "#question";
    byId("skip-link").textContent = "질문 입력으로 이동";
    if (qaPosition) {
      (qaPosition.focus?.isConnected ? qaPosition.focus : input).focus({preventScroll: true});
      window.scrollTo(0, qaPosition.top);
    }
    return;
  }
  if (manualView.hidden) qaPosition = {top: window.scrollY, focus: document.activeElement};
  qaView.hidden = true;
  manualView.hidden = false;
  byId("skip-link").href = "#manual-heading";
  byId("skip-link").textContent = "매뉴얼 본문으로 이동";
  const item = hash === "#manual" ? "" : hash.slice("#manual/".length);
  const itemRoute = hash !== "#manual";
  manualSearch.hidden = itemRoute;
  byId("manual-toc").hidden = !itemRoute;
  manualHeading.textContent = documents.get("ancestor") || manualTitle;
  manualHeading.focus({preventScroll: true});
  window.scrollTo(0, 0);
  if (itemRoute && !manualRecordId(item)) {
    manualRequest?.abort();
    manualRequest = undefined;
    manualContent.replaceChildren();
    manualStatus.textContent = "선택한 매뉴얼 항목을 찾을 수 없습니다.";
    return;
  }
  await loadManual(item);
}

async function loadManual(id) {
  manualRequest?.abort();
  const controller = new AbortController();
  manualRequest = controller;
  const query = manualQuery.value.trim();
  manualClear.hidden = !query;
  manualStatus.textContent = "매뉴얼을 불러오는 중입니다.";
  manualContent.replaceChildren();
  const base = "/api/manual/ancestor";
  const url = id ? base + "/" + encodeURIComponent(id)
    : base + (query ? "?" + new URLSearchParams({q: query}) : "");
  try {
    const response = await fetch(url, {signal: controller.signal});
    if (manualRequest !== controller) return;
    if (response.status === 404) {
      manualStatus.textContent = id ? "선택한 매뉴얼 항목을 찾을 수 없습니다."
        : "이 실행 환경에는 조상땅찾기 매뉴얼이 등록되어 있지 않습니다.";
      if (!id) manualSearch.hidden = true;
      return;
    }
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (manualRequest !== controller) return;
    if (id) {
      if (!result || result.id !== id) throw new Error();
      manualHeading.textContent = result.title || manualTitle;
      manualStatus.textContent = documents.get("ancestor") || manualTitle;
      renderManualRecord(result);
    } else {
      if (!Array.isArray(result?.records)) throw new Error();
      manualHeading.textContent = result.title || manualTitle;
      renderManualCatalog(result, query);
    }
  } catch {
    if (manualRequest !== controller) return;
    manualStatus.textContent = "매뉴얼을 불러오지 못했습니다.";
    const retry = element("button", "retry", "다시 불러오기");
    retry.type = "button";
    retry.addEventListener("click", () => loadManual(id));
    manualContent.append(retry);
  }
}

function renderSource(source, index) {
  if (source.doc === "building-official") return renderLegalSource(source, index);
  if (source.doc === "ancestor-public") {
    const item = element("p", "official-source");
    const url = officialLink(source.url, (host) => ["kgeop.go.kr", "www.gov.kr", "www.law.go.kr"].includes(host));
    if (url) {
      const link = element("a", "source-link", source.title + " ↗");
      setLink(link, url);
      item.append(link);
    } else {
      item.textContent = source.title;
    }
    return item;
  }
  const box = element("details", "source");
  box.open = index === 0;
  const summary = element("summary", "", source.title || source.section || "근거 원문");
  const docName = documents.get(source.doc) || source.doc;
  const meta = [docName, pageRange(source), printedPage(source)];
  if (source.section && source.section !== source.title) meta.push(source.section);
  if (source.kind) meta.push(source.kind);
  summary.append(element("span", "source-meta", meta.filter(Boolean).join(" · ")));
  box.append(summary);
  if (source.excerpt) box.append(element("blockquote", "", source.excerpt));
  const url = source.doc === "ancestor" ? "" : pdfLink(source.url);
  if (source.doc === "ancestor" && manualRecordId(source.id)) {
    const link = element("a", "source-link", "매뉴얼 항목 보기");
    link.href = manualHref(source.id);
    box.append(link);
  } else if (url) {
    const link = element("a", "source-link", "PDF 원문 열기 ↗");
    setLink(link, url);
    link.setAttribute("aria-label", (docName || "자료") + " " + pageRange(source) + " 열기 (새 창)");
    box.append(link);
  }
  return box;
}

function renderLegalSource(source, index) {
  const box = element("details", "source");
  box.open = index === 0;
  const building = source.doc === "building-official";
  const title = [source.title, source.article].filter(Boolean).join(" ");
  const summary = element("summary", "", title || "관련 조문");
  const kinds = {"ordinance-annex": "공식 별표", "ordinance-attachment": "첨부 조례", ordinance: "관할 조례"};
  const meta = [building ? source.kind || "공식 자료" : kinds[source.kind] || "국가 법령"];
  if (source.jurisdiction) meta.push(source.jurisdiction);
  if (!building || source.effective_on || source.effective_basis) {
    const effectiveLabel = source.effective_basis || "시행일";
    meta.push(effectiveLabel + (source.effective_on ? " " + source.effective_on : " 미확인"));
  }
  summary.append(element("span", "source-meta", meta.join(" · ")));
  box.append(summary);
  if (source.relevance) box.append(element("p", "legal-relevance", source.relevance));
  if (source.excerpt) box.append(element("blockquote", "", source.excerpt));
  const url = building
    ? officialLink(source.url, (host) => ["law.go.kr", "www.law.go.kr", "molit.go.kr", "www.molit.go.kr"].includes(host))
    : officialLawLink(source.url);
  if (url) {
    const publisher = new URL(url).hostname.endsWith("molit.go.kr") ? "국토교통부" : "국가법령정보센터";
    const link = element("a", "source-link", publisher + " 원문 ↗");
    setLink(link, url);
    link.setAttribute("aria-label", (title || "관련 조문") + " 원문 열기 (새 창)");
    box.append(link);
  }
  return box;
}

function renderOrdinance(ordinance) {
  const block = element("section", "answer-section");
  block.append(element("h3", "", "첨부 조례 근거"));
  const edition = [ordinance.title, ordinance.number, ordinance.effective_on && ordinance.effective_on + " 시행"].filter(Boolean);
  block.append(element("p", "legal-state", edition.join(" · ")));
  ordinance.sources.forEach((source, index) => block.append(renderLegalSource(source, index)));
  return block;
}

function renderLegal(legal) {
  const block = element("section", "answer-section legal-result");
  block.append(element("h3", "", "관련 법령"));
  const labels = {
    verified: "공식 조회 완료",
    partial: "일부 근거 확인",
    unavailable: "공식 조회 결과 없음",
    needs_scope: "추가 정보 필요",
    not_applicable: "조회 대상 미확인"
  };
  const label = labels[legal.status] || labels.unavailable;
  block.append(element("p", "legal-state", [label, legal.checked_on && "조회일 " + legal.checked_on].filter(Boolean).join(" · ")));
  if (typeof legal.summary === "string" && legal.summary) {
    block.append(element("p", "legal-summary", legal.summary));
  }
  if (Array.isArray(legal.notes)) {
    for (const note of legal.notes) block.append(element("p", "legal-note", note));
  }
  const sources = Array.isArray(legal.sources) ? legal.sources.filter((source) => source && typeof source === "object") : [];
  for (const [index, source] of sources.entries()) block.append(renderLegalSource(source, index));
  const candidates = element("ul", "legal-links");
  if (Array.isArray(legal.candidates)) {
    for (const candidate of legal.candidates) {
      const url = officialLawLink(candidate?.url);
      if (!url || typeof candidate.label !== "string" || !candidate.label) continue;
      const link = element("a", "source-link", candidate.label + " ↗");
      setLink(link, url);
      const item = element("li");
      item.append(link);
      candidates.append(item);
    }
  }
  if (candidates.childElementCount) {
    block.append(element("h4", "", "확인할 조문 링크"), candidates);
  } else if (!sources.length || legal.status === "partial") {
    const url = officialLawLink(legal.registry_url) || "https://www.law.go.kr/";
    const link = element("a", "source-link", "국가법령정보센터에서 조회 ↗");
    setLink(link, url);
    block.append(link);
  }
  return block;
}

const decisionOriginalApi = "/api/decision-original";

function decisionPdfUrl(value, id) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value, window.location.origin);
    const params = url.searchParams;
    if (url.origin === window.location.origin && url.pathname === decisionOriginalApi &&
        !url.username && !url.password && params.get("id") === id && params.get("format") === "pdf" &&
        Array.from(params.keys()).length === 2) return url.href;
  } catch {
    // An unusable PDF address leaves the official website link available.
  }
  return "";
}

function decisionTextSections(sections) {
  if (!Array.isArray(sections)) return null;
  const content = document.createDocumentFragment();
  const headings = [];
  function appendHeading(block, level, title) {
    const heading = element(level, "", title);
    heading.tabIndex = -1;
    block.append(heading);
    headings.push(heading);
  }

  for (const section of sections) {
    if (typeof section?.text !== "string" || !section.text.trim()) continue;
    const block = element("section", "decision-original-section");
    if (typeof section.title === "string" && section.title.trim()) {
      appendHeading(block, "h5", section.title.trim());
    }
    const subsections = section.subsections;
    // Use the source layout only when it accounts for the complete original text.
    if (Array.isArray(subsections) &&
        subsections.every(item => typeof item?.title === "string" && typeof item?.text === "string") &&
        subsections.map(item => [item.title, item.text].filter(Boolean).join("\n")).join("\n\n") === section.text) {
      for (const item of subsections) {
        if (item.title) appendHeading(block, "h6", item.title);
        if (item.text) block.append(element("p", "", item.text));
      }
    } else {
      block.append(element("p", "", section.text));
    }
    content.append(block);
  }
  if (headings.length > 1) {
    const navigation = element("nav", "decision-original-navigation");
    navigation.setAttribute("aria-label", "원문 항목 이동");
    for (const heading of headings) {
      const jump = element("button", "decision-original-jump", heading.textContent);
      jump.type = "button";
      jump.addEventListener("click", () => {
        heading.focus({preventScroll: true});
        heading.scrollIntoView({block: "start"});
      });
      navigation.append(jump);
    }
    content.prepend(navigation);
  }
  return content.childElementCount ? content : null;
}

function decisionOriginalContent(result, record) {
  if (result?.kind === "text") {
    const content = decisionTextSections(result.sections);
    const url = officialDecisionLink(result.official_url);
    if (content && url) {
      const link = element("a", "source-link", "국세법령정보시스템 원문 열기 ↗");
      setLink(link, url);
      const source = element("p", "official-source");
      source.append(link);
      content.prepend(source);
    }
    return content;
  }
  if (result?.kind !== "pdf") return null;

  const content = document.createDocumentFragment();
  const sections = decisionTextSections(result.sections);
  if (sections) {
    const textView = element("details", "decision-pdf-text");
    textView.open = window.matchMedia("(max-width: 720px)").matches;
    textView.append(element("summary", "", "PDF 본문 텍스트"), sections);
    content.append(textView);
  }
  const url = decisionPdfUrl(result.url, record.id);
  if (url) {
    const frame = element("iframe", "decision-original-pdf");
    frame.title = record.title + " PDF 원문";
    frame.referrerPolicy = "no-referrer";
    frame.src = url;
    content.append(frame);
  }
  return content.childElementCount ? content : null;
}

function decisionOriginalReader(record) {
  const toggle = element("button", "decision-original-toggle", "원문 전체 보기");
  const panel = element("div", "decision-original");
  panel.id = "decision-original-" + (++decisionOriginalCount);
  panel.hidden = true;
  panel.setAttribute("role", "region");
  panel.setAttribute("aria-label", record.title + " 원문");
  toggle.type = "button";
  toggle.setAttribute("aria-controls", panel.id);
  toggle.setAttribute("aria-expanded", "false");
  let loading = false;
  let loaded = false;

  async function load() {
    if (loaded || loading) return;
    loading = true;
    const status = element("p", "legal-note", "공식 원문을 불러오는 중입니다.");
    status.setAttribute("role", "status");
    panel.replaceChildren(status);
    let message = "공식 원문을 불러오지 못했습니다. 다시 시도하거나 공식 사이트에서 확인하세요.";
    let alternateUrl = "";
    try {
      const response = await fetch(decisionOriginalApi + "?" + new URLSearchParams({id: record.id}));
      const result = await response.json();
      if (result?.kind === "unavailable" && typeof result.message === "string" && result.message.trim()) {
        message = result.message;
        alternateUrl = officialDecisionLink(result.alternate_url);
      }
      const content = response.ok ? decisionOriginalContent(result, record) : null;
      if (content) {
        panel.replaceChildren(content);
        if (typeof result.message === "string" && result.message.trim()) {
          panel.prepend(element("p", "legal-note", result.message));
        }
        loaded = true;
      }
    } catch {
      // Keep the original link and retry available during a network failure.
    } finally {
      loading = false;
    }
    if (!loaded) {
      status.textContent = message;
      if (alternateUrl) {
        const alternative = element("a", "source-link", "국세법령정보시스템에서 검색 ↗");
        setLink(alternative, alternateUrl);
        panel.append(alternative);
      }
      const retry = element("button", "retry", "원문 다시 불러오기");
      retry.type = "button";
      retry.addEventListener("click", () => {
        toggle.focus();
        load();
      });
      panel.append(retry);
    }
  }

  toggle.addEventListener("click", () => {
    const open = panel.hidden;
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "원문 접기" : "원문 전체 보기";
    if (open) load();
  });
  return {toggle, panel};
}

function renderDecision(record) {
  const box = element("details", "source decision");
  box.open = true;
  const summary = element("summary", "", record.title);
  const date = record.date && record.date_basis === "게시일" ? "게시일 " + record.date : record.date;
  const meta = [record.agency, date, record.number, record.summary_kind].filter((value) => typeof value === "string" && value.trim());
  if (meta.length) summary.append(element("span", "source-meta", meta.join(" · ")));
  box.append(summary);
  if (typeof record.summary === "string" && record.summary.trim()) {
    box.append(element("p", "decision-summary", record.summary));
  }
  const actions = element("div", "decision-actions");
  const reader = typeof record.id === "string" && /^[a-z0-9-]{1,80}$/.test(record.id) ? decisionOriginalReader(record) : null;
  if (reader) actions.append(reader.toggle);
  const url = officialDecisionLink(record.url);
  if (url) {
    const link = element("a", "source-link", "공식 원문 열기 ↗");
    setLink(link, url);
    link.setAttribute("aria-label", record.title + " 공식 원문 열기 (새 창)");
    actions.append(link);
  }
  if (actions.childElementCount) box.append(actions);
  if (reader) box.append(reader.panel);
  return box;
}

function renderMoreDecisions(records) {
  const more = element("details", "decision-more");
  const next = element("button", "decision-original-toggle decision-next");
  next.type = "button";
  let shown = 0;
  const appendPage = () => {
    const page = records.slice(shown, shown + 15).map(renderDecision);
    next.before(...page);
    shown += page.length;
    next.hidden = shown === records.length;
    next.textContent = "다음 자료 보기 (" + (records.length - shown) + "건 남음)";
    return page[0];
  };
  more.append(element("summary", "", "관련 자료 더 보기 (" + records.length + "건)"), next);
  more.addEventListener("toggle", () => {
    if (more.open && !shown) appendPage();
  });
  next.addEventListener("click", () => appendPage()?.querySelector("summary")?.focus());
  return more;
}

function renderDecisions(decisions) {
  const block = element("section", "answer-section decision-result");
  block.append(element("h3", "", "관련 판례·결정·질의회신"));
  const lookupDate = typeof decisions.checked_on === "string" && /^\d{4}-\d{2}-\d{2}$/.test(decisions.checked_on)
    ? "공식 조회일 " + decisions.checked_on : "";
  if (lookupDate) block.append(element("p", "legal-state", lookupDate));
  if (typeof decisions.message === "string" && decisions.message.trim()) {
    block.append(element("p", "legal-note", decisions.message.trim()));
  }
  const records = decisions.records.filter((record) => record && typeof record.title === "string" && record.title.trim());
  const types = [
    ["precedent", "판례"],
    ["constitutional", "헌재 결정례"],
    ["molit", "국토부 질의회신"],
    ["acrc", "권익위 의결"]
  ];
  let found = false;
  for (const [type, title] of types) {
    const matches = records.filter((record) => record.type === type);
    if (!matches.length) continue;
    const group = element("section", "decision-group");
    group.dataset.type = type;
    group.append(element("h4", "", title + " · " + matches.length.toLocaleString("ko-KR") + "건"));
    for (const record of matches.slice(0, 3)) group.append(renderDecision(record));
    if (matches.length > 3) group.append(renderMoreDecisions(matches.slice(3)));
    block.append(group);
    found = true;
  }
  if (!found) block.append(element("p", "legal-note", "이 질문과 관련된 자료를 찾지 못했습니다."));
  return block;
}

function textList(items, className) {
  if (!Array.isArray(items)) return null;
  const list = element("ul", className);
  for (const item of items) {
    if (typeof item === "string" && item.trim()) list.append(element("li", "", item.trim()));
  }
  return list.childElementCount ? list : null;
}

function renderAnswer(question, jurisdiction, reply) {
  const card = element("article", "answer-card");
  card.dataset.status = reply.status;
  const types = {
    matched: "자료 기반 답변",
    related: "관련 자료 검토",
    insufficient: "판단 근거 부족"
  };
  const questionBlock = element("header", "answer-question");
  const labels = element("div", "answer-label-row");
  labels.append(element("p", "answer-label", "질문 요지"), element("span", "response-type", types[reply.status]));
  const heading = element("h2", "answer-heading", question);
  heading.tabIndex = -1;
  questionBlock.append(labels, heading);
  if (jurisdiction) questionBlock.append(element("p", "answer-jurisdiction", "확인 대상 소재지 · " + jurisdiction));
  const body = element("div", "answer-body");
  card.append(questionBlock, body);
  const ancestor = reply.topic === "조상땅찾기";
  const building = reply.basis === "building-special-act";
  const ordinanceBasis = reply.basis === "ordinance-attachment";
  const ordinance = Array.isArray(reply.ordinance?.sources) && reply.ordinance.sources.length ? reply.ordinance : null;
  const legal = reply.legal && typeof reply.legal === "object" ? reply.legal : undefined;
  const sources = Array.isArray(reply.sources) ? reply.sources : [];
  const summary = element("section", "answer-section case-result");
  summary.append(element("h3", "", "답변 요지"));
  if (building) {
    summary.append(element("p", "answer-basis", "특정건축물정리법 기준"));
  } else if (ordinanceBasis) {
    summary.append(element("p", "answer-basis", "첨부 조례 기준"));
  } else if (sources.length) {
    const title = ancestor
      ? (reply.basis === "public" ? "조상땅찾기 공식 안내" : "조상땅찾기 민원업무매뉴얼")
      : "2022년 사례집·편람";
    summary.append(element("p", "answer-basis", title));
  }
  summary.append(element("p", "answer-text", reply.answer));
  if (sources.length) {
    const references = element("div", "primary-references");
    const title = building ? "공식 법령 근거" : reply.basis === "public" ? "공식 안내 근거" : "주요 자료 근거";
    references.append(element("h4", "", title));
    sources.forEach((source, index) => references.append(renderSource(source, index)));
    summary.append(references);
  }
  body.append(summary);
  const reviewList = textList(reply.review, "review-list");
  if (reviewList) {
    const review = element("section", "answer-section");
    review.append(element("h3", "", "검토 내용"), reviewList);
    body.append(review);
  }
  const notesList = textList(reply.notes);
  if (notesList) {
    const notes = element("section", "answer-section");
    const panel = element("div", "answer-notes");
    panel.append(notesList);
    notes.append(element("h3", "", "확인 사항"), panel);
    body.append(notes);
  }
  if (ordinance && ordinanceBasis) body.append(renderOrdinance(ordinance));
  if (Array.isArray(reply.decisions?.records)) body.append(renderDecisions(reply.decisions));
  if (legal && legal.status !== "not_applicable") body.append(renderLegal(legal));
  if (ordinance && !ordinanceBasis) body.append(renderOrdinance(ordinance));
  if (Array.isArray(reply.followups) && reply.followups.length) {
    const followups = element("section", "answer-section followups");
    followups.append(element("h3", "", "이어서 검토할 질문"));
    for (const text of reply.followups) {
      const button = element("button", "followup", text);
      button.type = "button";
      button.addEventListener("click", () => {
        if (busy) return;
        input.value = text;
        form.requestSubmit();
      });
      followups.append(button);
    }
    body.append(followups);
  }
  return card;
}

function showAnswer(question, jurisdiction, reply) {
  if (latest.firstElementChild) {
    const previous = element("details", "past-item");
    previous.append(element("summary", "", history[history.length - 1].question), latest.firstElementChild);
    pastList.prepend(previous);
    past.hidden = false;
    // Only the current answer's suggestions belong to the active conversation.
    previous.querySelector(".followups")?.remove();
  }
  const selectedPlace = reply.legal?.jurisdiction;
  if (typeof selectedPlace === "string" && selectedPlace && selectedPlace.length <= 60) {
    jurisdiction = selectedPlace;
    if (!jurisdictionInput.value.trim()) jurisdictionInput.value = selectedPlace;
  }
  const card = renderAnswer(question, jurisdiction, reply);
  latest.replaceChildren(card);
  history.push({question});
  latest.hidden = false;
  reset.hidden = false;
  input.value = "";
  input.placeholder = "이어 묻고 싶은 내용이나 조건을 입력하세요.";
  if (!qaView.hidden) card.querySelector(".answer-heading").focus();
}

function setBusy(state) {
  busy = state;
  submit.disabled = state;
  input.readOnly = state;
  jurisdictionInput.readOnly = state;
  reset.disabled = state;
  form.setAttribute("aria-busy", String(state));
  examples.querySelectorAll("button").forEach((button) => { button.disabled = state; });
}

async function ask(event) {
  event.preventDefault();
  if (busy) return;
  const question = input.value.trim();
  const jurisdiction = jurisdictionInput.value.trim();
  if (!question) {
    input.focus();
    message.className = "message error";
    message.textContent = "질문 내용을 입력해 주세요.";
    return;
  }
  setBusy(true);
  message.className = "message";
  message.textContent = "업무 자료와 관련 근거를 찾고 있습니다.";
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({question, jurisdiction, history: history.slice(-6)})
    });
    const reply = await response.json();
    if (!response.ok || typeof reply.answer !== "string" || !["matched", "related", "insufficient"].includes(reply.status)) {
      throw new Error();
    }
    showAnswer(question, jurisdiction, reply);
    message.textContent = "";
  } catch {
    message.className = "message error";
    message.textContent = "답변을 불러오지 못했습니다. 프로그램 실행 상태를 확인한 뒤 다시 질문해 주세요.";
  } finally {
    setBusy(false);
  }
}

form.addEventListener("submit", ask);
input.addEventListener("keydown", (event) => {
  // Some browsers report 229 when Enter finishes an IME composition.
  if (event.key !== "Enter" || event.shiftKey || event.altKey || event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!busy && !event.repeat) form.requestSubmit();
});
examples.querySelectorAll(".example").forEach((button) => {
  button.addEventListener("click", () => {
    if (busy) return;
    input.value = button.dataset.question || button.querySelector(".example-text").textContent;
    form.requestSubmit();
  });
});
reset.addEventListener("click", () => {
  if (busy) return;
  history.length = 0;
  latest.replaceChildren();
  pastList.replaceChildren();
  latest.hidden = true;
  past.hidden = true;
  reset.hidden = true;
  input.value = "";
  jurisdictionInput.value = "";
  input.placeholder = initialPlaceholder;
  message.textContent = "";
  input.focus();
});
loadDocuments();
manualSearch.addEventListener("submit", (event) => {
  event.preventDefault();
  loadManual("");
});
manualClear.addEventListener("click", () => {
  manualQuery.value = "";
  manualQuery.focus();
  loadManual("");
});
byId("skip-link").addEventListener("click", (event) => {
  if (manualView.hidden) return;
  event.preventDefault();
  manualHeading.focus();
});
window.addEventListener("hashchange", showManualRoute);
showManualRoute();
