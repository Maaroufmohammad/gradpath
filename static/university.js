// Suggests universities while typing, and forgives typos and missing accents.
(() => {
  const input = document.getElementById("uni"), data = document.getElementById("uni-data");
  if (!input || !data) return;
  const all = JSON.parse(data.textContent), list = document.getElementById("uni-list"), country = document.getElementById("uni-country");
  const clean = (text) => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\buni(v|versitat|versita|versite|versidad)?\b\.?/g, "university").replace(/[^a-z0-9]+/g, " ").trim();
  const skip = new Set(["of", "the", "university", "and", "di", "de"]);
  let shown = [], active = -1;

  function distance(a, b) {  // how many letters differ
    let row = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      let last = row[0]++;
      for (let j = 1; j <= b.length; j++) [last, row[j]] = [row[j], Math.min(row[j] + 1, row[j - 1] + 1, last + (a[i - 1] !== b[j - 1]))];
    }
    return row[b.length];
  }
  function score(typed, name) {  // 0 is perfect, null is no match
    let total = 0;
    for (const word of typed) {
      let best = 9;
      for (const other of name) {
        if (other.startsWith(word)) { best = 0; break; }
        if (word.length > 3) best = Math.min(best, distance(word, other), distance(word, other.slice(0, word.length)));
      }
      if (best > (word.length > 6 ? 2 : word.length > 3 ? 1 : 0)) return null;
      total += best;
    }
    return total;
  }
  const names = all.map((u) => ({ ...u, words: (clean(u.name) + " " + clean(u.country)).split(" ") }));
  function find(text) {
    const words = clean(text).split(" ").filter(Boolean), useful = words.filter((w) => !skip.has(w));
    return names.map((u) => ({ u, s: score(useful.length ? useful : words, u.words) })).filter((x) => x.s !== null)
      .sort((a, b) => a.s - b.s || b.u.count - a.u.count).slice(0, 8).map((x) => x.u);
  }
  const known = () => all.some((u) => clean(u.name) === clean(input.value));
  function close() { list.hidden = true; active = -1; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
  function choose(u) { input.value = u.name; country.hidden = true; close(); }
  function mark() {
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", i === active));
    if (active >= 0) { input.setAttribute("aria-activedescendant", "uni-" + active); list.children[active].scrollIntoView({ block: "nearest" }); }
  }
  function show() {
    shown = find(input.value);
    list.replaceChildren(...shown.map((u, i) => {
      const li = document.createElement("li"), small = document.createElement("small");
      li.id = "uni-" + i; li.setAttribute("role", "option"); li.textContent = u.name;
      small.textContent = u.country + (u.count ? ", " + u.count + " courses accepted before" : "");
      li.append(small);
      li.onmousedown = (e) => { e.preventDefault(); choose(u); };
      return li;
    }));
    active = -1; list.hidden = !shown.length; input.setAttribute("aria-expanded", String(!list.hidden));
    country.hidden = known() || shown.length > 0 || !input.value.trim();
  }
  input.oninput = show;
  input.onfocus = show;
  input.onblur = () => { close(); country.hidden = known() || !input.value.trim(); };
  input.onkeydown = (e) => {
    if (e.key === "Escape") return close();
    if (list.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); active = (active + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length; mark(); }
    if (e.key === "Enter" && active >= 0) { e.preventDefault(); choose(shown[active]); }
  };
})();
