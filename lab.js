const $ = (id) => document.getElementById(id);
const put = (id, value) => ($(id).textContent = value);
const cases = JSON.parse($("fixtures").textContent);
let selected = 0,
  allIds = cases.map((_, idx) => idx),
  matching = allIds,
  view = "capture";
const labels = { pass: "Advance", review: "Review", block: "Block" };
const status = (id, route) => {
  put(id, labels[route]);
  $(id).className = route;
};
const selectedResult = () =>
  cases[selected].decisions.find(
    (d) => String(d.verify_exit) === $("test").value,
  );
function render() {
  const c = cases[selected],
    decision = selectedResult();
  put(
    "provider",
    c.provider === "codex" ? "Codex · JSONL" : "Claude Code · JSON",
  );
  put("title", c.title);
  put("description", c.explanation);
  put("worker", c.worker_exit);
  put("attempt", "docs.17");
  status("basic", c.worker_exit === 0 ? "pass" : "block");
  put("basicHint", "worker_exit = " + c.worker_exit);
  status("route", decision.route);
  $("result").className = "result " + decision.route;
  put("reason", decision.reasons.join(" · ") || "All checks passed");
  put(
    "events",
    decision.events === 1 ? "1 event" : decision.events + " events",
  );
  put(
    "sample",
    view === "capture" ? c.capture : JSON.stringify(decision, null, 2),
  );
  $("sample").scrollTop = 0;
  $("picker").value = String(selected);
  for (const b of $("list").children)
    b.setAttribute("aria-pressed", String(Number(b.value) === selected));
  for (const key of ["capture", "report"])
    $(key).setAttribute("aria-pressed", String(key === view));
  put(
    "mode",
    decision.verify_exit === c.verify_exit ? "Original case" : "Test changed",
  );
  put("position", matching.indexOf(selected) + 1 + " / " + matching.length);
}
function choose(i) {
  selected = i;
  $("test").value = String(cases[i].verify_exit);
  render();
}
function filterBy(button) {
  const key = button.textContent.toLowerCase();
  for (const b of button.parentElement.children)
    b.setAttribute("aria-pressed", String(b === button));
  matching = allIds.filter((i) => key === "all" || cases[i].provider === key);
  $("list").replaceChildren();
  $("picker").replaceChildren();
  put("count", matching.length);
  for (const i of matching) {
    const b = document.createElement("button"),
      num = document.createElement("span");
    num.textContent = String(i + 1).padStart(2, "0");
    b.append(num, cases[i].title);
    b.value = i;
    b.onclick = () => choose(i);
    $("list").append(b);
    $("picker").append(new Option(cases[i].title, String(i)));
  }
  $("list").scrollTop = 0;
  choose(matching[0]);
}
const filters = document.querySelectorAll(".filter button");
for (const b of filters) b.onclick = () => filterBy(b);
$("test").onchange = render;
$("picker").onchange = () => choose(Number($("picker").value));
$("reset").onclick = () => choose(selected);
$("next").onclick = () => {
  choose(matching[(matching.indexOf(selected) + 1) % matching.length]);
  const el = $("list").querySelector("[aria-pressed=true]");
  if (
    el.offsetTop < $("list").scrollTop ||
    el.offsetTop + el.offsetHeight >
      $("list").scrollTop + $("list").clientHeight
  )
    $("list").scrollTop = el.offsetTop;
};
for (const key of ["capture", "report"])
  $(key).onclick = () => {
    view = key;
    render();
  };
filterBy(filters[0]);
