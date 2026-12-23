const $ = (id) => document.getElementById(id);
const make = (tag, text, className) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
};

const databases = new Map();
let pending = null; // the AbortController of the question being answered

async function post(url, body, signal) {
  let response;
  try {
    response = await fetch(url, body instanceof File
      ? { method: "POST", body }
      : { method: "POST", signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("The server did not respond. Check your connection and try again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : `The request failed (${response.status}).`);
  }
  return data;
}

function addDatabase(db) {
  databases.set(db.id, db);
  const input = make("input"), label = make("label", undefined, "tab");
  Object.assign(input, { type: "radio", name: "db", value: db.id, checked: true });
  label.append(input, make("span", db.label.replace(/ \(.*\)$/, "")));
  $("db").append(label);
}

const currentDatabase = () => document.querySelector("[name=db]:checked").value;

function showDatabase() {
  const db = databases.get(currentDatabase());
  $("tables").replaceChildren(...db.tables.map((t) => {
    const li = make("li");
    li.append(make("strong", t.name), t.columns.join(", "));
    return li;
  }));
  $("tables-h").textContent = `See its ${plural(db.tables.length, "table")}`;
  $("suggestions").hidden = !db.questions.length;
  $("suggestions").querySelector("div").replaceChildren(...db.questions.map((q) => {
    const button = make("button", q);
    button.type = "button";
    button.onclick = () => { $("question").value = q; $("form").requestSubmit(); };
    return button;
  }));
}

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

function showResult(article, result, edited = false) {
  article.querySelector(".result").hidden = false;
  const error = article.querySelector(".result .fault");
  error.hidden = !result.error;
  error.textContent = result.error ? `SQLite could not run this: ${result.error}` : "";
  const table = article.querySelector(".table");
  const count = article.querySelector(".count");
  count.hidden = Boolean(result.error);
  table.hidden = !result.rows.length;
  const source = edited ? " from your SQL" : "";
  count.textContent = !result.rows.length ? `${edited ? "Your SQL" : "The query"} ran but found no rows.`
    : result.truncated ? `First ${plural(result.rows.length, "row")}${source}; the rest were cut off` : plural(result.rows.length, "row") + source;
  const numeric = result.columns.map((_, i) => result.rows.some((r) => r[i] !== null) && result.rows.every((r) => r[i] === null || typeof r[i] === "number"));
  const head = make("tr");
  head.append(...result.columns.map((c, i) => {
    const th = make("th", c, numeric[i] ? "number" : "");
    th.scope = "col";
    return th;
  }));
  table.querySelector("thead").replaceChildren(head);
  table.querySelector("tbody").replaceChildren(...result.rows.map((row) => {
    const tr = make("tr");
    tr.append(...row.map((v, i) => {
      const td = make("td", v ?? "NULL", `${numeric[i] ? "number" : ""}${v === null ? " null" : ""}`);
      if (typeof v === "string" && v.length > 50) td.title = v; // long values are clipped on screen
      return td;
    }));
    return tr;
  }));
}

// Largest group first; failures never win. Sorting is stable, so a tie goes to the earliest draft, as in the pipeline.
const groupDrafts = (candidates) => [...new Set(candidates.map((c) => c.group))]
  .map((g) => candidates.map((c, i) => ({ ...c, n: i + 1 })).filter((c) => c.group === g))
  .sort((a, b) => b[0].votes - a[0].votes);

// One machine part per draft, with its number; the text beside them says the same in words.
function tokens(numbers) {
  const row = make("span", undefined, "toks");
  row.setAttribute("aria-hidden", "true");
  for (const n of numbers) {
    const token = make("i", n, `tok d${n}`);
    token.insertAdjacentHTML("afterbegin", `<svg><use href="art/parts.svg#t${n}"/></svg>`);
    row.append(token);
  }
  return row;
}

// The print: three parts come loose while drafts are written, then the winning group closes over one hole.
// Drafts 4 and 5 appear only if they were needed.
const LOOSE = [[-46, -40], [48, -34], [2, 50]];
const ASIDE = [[88, 82], [-76, 82], [88, -76], [-76, -76], [0, 0]];
function movePrint(label, count, place, working = false) {
  $("proof").classList.toggle("working", working);
  $("proof").setAttribute("aria-label", label);
  $("hub").textContent = count;
  $("off").textContent = "";
  $("proof").querySelectorAll("g").forEach((part, i) => {
    const [[x, y], scale, turn, failed = false] = place(i);
    part.style.transform = `translate(${x}px, ${y}px) rotate(${turn}deg) scale(${scale})`;
    part.classList.toggle("failed", failed);
  });
}
const UNWRITTEN = [[0, 0], 0, 0];
const loosePrint = (label, working) => movePrint(label, "", (i) => i < 3 ? [LOOSE[i], 0.42, 0, !working] : UNWRITTEN, working);
function votedPrint(candidates) {
  const [first] = groupDrafts(candidates), won = first[0].error ? [] : first.map((c) => c.n - 1);
  let aside = 0;
  movePrint(won.length ? `${won.length} of ${plural(candidates.length, "part")} line up, one for each draft in the winning group` : "No parts line up: every draft failed",
    won.length || "", (i) => i >= candidates.length ? UNWRITTEN
      : won.includes(i) ? [[0, 0], 1, i * 7] : [ASIDE[aside++], 0.4, 20, candidates[i].error !== null]);
}

function showVotes(article, candidates) {
  const votes = article.querySelector(".votes");
  const all = candidates.length;
  votes.hidden = false;
  if (all < 2) return votes.replaceChildren(make("p", "One draft, so there is no vote."));
  const list = make("ul");
  groupDrafts(candidates).forEach((group, g) => {
    const failed = Boolean(group[0].error);
    const who = group.length === all ? `All ${all} drafts` : g ? plural(group.length, "draft") : `${group.length} of ${all} drafts`;
    const summary = make("summary");
    summary.append(tokens(group.map((c) => c.n)), `${who} ${failed ? "failed" : g ? "returned different rows" : "returned these rows"}`);
    const details = make("details");
    details.append(summary);
    for (const c of group) {
      if (c.repaired_from !== null) details.append(make("p", `Draft ${c.n}, as first written. SQLite rejected it:`), make("pre", c.repaired_from));
      details.append(make("p", `Draft ${c.n}${c.repaired_from !== null ? ", after one repair" : ""}:`), make("pre", c.sql));
      if (c.error) details.append(make("p", `Failed: ${c.error}`, "fault"));
    }
    const li = make("li", undefined, failed ? "failed" : g ? "odd" : "");
    li.append(details);
    list.append(li);
  });
  votes.replaceChildren(list);
}

async function answer(article, db, question, mode, signal) {
  const note = article.querySelector(".note");
  if (mode !== "baseline") loosePrint("Three loose machine parts, one for each draft being written", true);
  const doing = mode === "baseline" ? "Writing one draft" : mode === "full" ? "Writing drafts, running them and counting votes" : "Working on it";
  const started = performance.now();
  const tick = () => { note.textContent = `${doing}… ${Math.round((performance.now() - started) / 1000)} s`; };
  tick();
  const timer = setInterval(tick, 1000);
  try {
    const a = await post("/api/ask", { db, question, mode }, signal);
    note.hidden = !a.saved;
    note.textContent = "This is a saved answer; the live API is unavailable right now.";
    const facts = [["Cost", `$${a.cost.toFixed(4)}`]];
    if (a.seconds !== null) facts.push(["Time", `${a.seconds.toFixed(1)} s`]);
    article.querySelector(".facts").replaceChildren(...facts.map(([k, v]) => {
      const div = make("div");
      div.append(make("dt", k), make("dd", v));
      return div;
    }));
    showVotes(article, a.candidates);
    if (mode !== "baseline") votedPrint(a.candidates);
    showResult(article, a.result);
    showEditor(article, db, a.sql, a.result);
    return a;
  } catch (e) {
    note.classList.add("fault");
    if (mode !== "baseline") loosePrint("No vote was counted", false);
    note.textContent = e.name === "AbortError" ? "Stopped. Drafts already requested still count towards the daily budget." : e.message;
    return { failed: note.textContent };
  } finally {
    clearInterval(timer);
  }
}

function showEditor(article, db, original, result) {
  article.querySelector(".editor").hidden = false;
  const sql = article.querySelector(".sql"), run = article.querySelector(".run"), undo = article.querySelector(".undo");
  sql.value = original;
  sql.oninput = () => {
    run.disabled = !sql.value.trim() || sql.value === original;
    undo.hidden = !original || sql.value === original;
  };
  undo.onclick = () => {
    sql.value = original;
    sql.oninput();
    showResult(article, result);
    sql.focus();
  };
  run.onclick = async () => {
    const sent = sql.value;
    run.disabled = true;
    try {
      const edited = await post("/api/run", { db, sql: sent });
      if (sql.value !== original) showResult(article, edited, true);
    } catch (e) {
      const error = article.querySelector(".result .fault");
      article.querySelector(".result").hidden = error.hidden = false;
      error.textContent = e.message;
    } finally {
      sql.oninput();
    }
  };
  sql.onkeydown = (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      run.click();
    }
  };
}

function addArticle(title, mode) {
  const article = $("answer").content.cloneNode(true).querySelector("article");
  article.querySelector("h3").textContent = title;
  article.querySelector(".table").setAttribute("aria-label", `${title}: result rows`);
  const sql = article.querySelector(".sql");
  sql.id = `sql-${mode}`;
  article.querySelector(".editor label").htmlFor = sql.id;
  $("panels").append(article);
  return article;
}

// Rows in any order, with float noise removed, as the pipeline compares them.
const fingerprint = (rows) => JSON.stringify(rows.map((row) => JSON.stringify(row.map((v) => typeof v === "number" ? Number(v.toPrecision(9)) : v))).sort());

function agreement({ failed, candidates }) {
  if (failed) return [];
  if (candidates.length < 2) return ["Answered with one cheap call."];
  const [first] = groupDrafts(candidates);
  return [first[0].error ? "No draft produced SQL that runs."
    : first.length === candidates.length ? `All ${first.length} drafts agree.` : `${first.length} of ${candidates.length} drafts agree.`];
}

function verdict(single, full) {
  if (single.failed && full.failed) return [];
  if (single.failed || full.failed) return [`Only the ${single.failed ? "drafts" : "single prompt"} finished.`, "There is nothing to compare it with."];
  const s = single.result, f = full.result;
  const outcome = s.error && f.error ? "Neither one produced SQL that runs."
    : s.error ? "Only the drafts produced SQL that runs."
    : f.error ? "Only the single prompt produced SQL that runs."
    : s.truncated || f.truncated ? "There are too many rows to compare the two."
    : fingerprint(s.rows) === fingerprint(f.rows) ? "Both returned the same rows." : "The two returned different rows.";
  const cost = full.cost - single.cost;
  const time = full.seconds === null || single.seconds === null ? 0 : full.seconds - single.seconds;
  return [outcome, `The drafts cost $${Math.abs(cost).toFixed(4)} ${cost < 0 ? "less" : "more"}`
    + (Math.abs(time) < 0.05 ? "." : ` and took ${Math.abs(time).toFixed(1)} s ${time < 0 ? "less" : "longer"}.`)];
}

$("form").onsubmit = async (event) => {
  event.preventDefault();
  if (pending) return pending.abort();
  pending = new AbortController();
  const db = currentDatabase();
  const question = $("question").value.trim();
  const compare = $("compare").checked;
  const modes = compare ? [["One prompt", "baseline"], ["Drafts with a vote", "full"]] : [["Answer", "auto"]];
  $("asked").textContent = question;
  $("verdict").textContent = "";
  $("panels").replaceChildren();
  $("ask").classList.add("asked");
  $("submit").firstChild.textContent = "Stop";
  $("submit").formNoValidate = true; // stopping must work whatever the question box holds
  $("suggestions").disabled = true;
  $("answers").hidden = false;
  const articles = modes.map(([title, mode]) => addArticle(title, mode));
  scrollTo(0, 0);
  const replies = await Promise.all(modes.map(([, mode], i) => answer(articles[i], db, question, mode, pending.signal)));
  if (compare && replies[0].failed && replies[0].failed === replies[1].failed) {
    articles[1].remove();
    articles[0].querySelector("h3").textContent = "No answer";
  }
  // Without an answer there is still a database to query by hand.
  replies.forEach((reply, i) => { if (reply.failed) showEditor(articles[i], db, "", null); });
  const [headline, detail] = compare ? verdict(...replies) : agreement(replies[0]);
  $("verdict").replaceChildren(headline ?? "", ...(detail ? [" ", make("span", detail)] : []));
  $("submit").firstChild.textContent = "Ask";
  $("submit").formNoValidate = false;
  $("suggestions").disabled = false;
  pending = null;
};

$("question").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!pending && !$("submit").disabled) $("form").requestSubmit();
  }
};
$("db").onchange = showDatabase;

function uploadStatus(text, fault = false) {
  $("upload-status").textContent = text;
  $("upload-status").classList.toggle("fault", fault);
}

$("file").onchange = async () => {
  const file = $("file").files[0];
  if (!file) return;
  if (file.size > 10_000_000) {
    uploadStatus("Files can be at most 10 MB.", true);
  } else {
    uploadStatus("Uploading…");
    try {
      const db = await post(`/api/upload?name=${encodeURIComponent(file.name)}`, file);
      addDatabase(db);
      showDatabase();
      uploadStatus(`Uploaded ${db.label}. It is deleted when the server restarts.`);
    } catch (e) {
      uploadStatus(e.message, true);
    }
  }
  $("file").value = "";
};

fetch("/api/info").then((r) => r.json()).then((info) => {
  info.databases.forEach(addDatabase);
  document.querySelector("[name=db]").checked = true;
  showDatabase();
  $("submit").disabled = false;
}).catch(() => uploadStatus("The server did not respond. Reload the page to try again.", true));
