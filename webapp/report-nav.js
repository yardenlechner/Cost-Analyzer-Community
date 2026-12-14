document.addEventListener("click", event => {
  const link = event.target.closest("a[href]");
  if (!link) return;
  const href = link.getAttribute("href");
  if (!href || href.startsWith("#") || (link.hasAttribute("download") && /^(blob:|data:)/.test(href))) return;
  event.preventDefault();
  parent.postMessage({kind: "smf-report-nav", href}, "*");
}, true);
