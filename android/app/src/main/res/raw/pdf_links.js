(() => {
  if (window.landqaPdfLinks || !document.body) return;
  window.landqaPdfLinks = true;
  const selector = "iframe.decision-original-pdf";
  function replaceFrame(frame) {
    const url = new URL(frame.src, location.href);
    if (url.origin !== location.origin || url.pathname !== "/api/decision-original" ||
        url.searchParams.get("format") !== "pdf") return;
    const wrapper = document.createElement("p");
    wrapper.className = "official-source";
    const link = document.createElement("a");
    link.className = "source-link";
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "PDF 원문을 브라우저에서 열기 ↗";
    wrapper.append(link);
    frame.replaceWith(wrapper);
  }
  function scan(node) {
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.matches(selector)) replaceFrame(node);
    node.querySelectorAll(selector).forEach(replaceFrame);
  }
  scan(document.body);
  new MutationObserver(records => {
    for (const record of records) record.addedNodes.forEach(scan);
  }).observe(document.body, {childList: true, subtree: true});
})();
