// Route pages: a link to #stops-southbound, #neighborhoods, or #connections opens that
// disclosure and scrolls to it, on load and on later in-page links.

/** Opens the <details> the address's #fragment names, if any. */
export function openLinkedDisclosure(doc) {
  const open = () => {
    const id = decodeURIComponent(doc.defaultView.location.hash.slice(1));
    const target = id ? doc.getElementById(id) : null;
    if (target?.tagName !== 'DETAILS') return;
    target.open = true;
    target.scrollIntoView();
  };
  doc.defaultView.addEventListener('hashchange', open);
  open();
}
