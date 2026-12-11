// No build step and no CDN: the app runs air-gapped. Every URL is relative so
// the Hopsworks proxy mount works without the app knowing its prefix, except the
// document links, which the ingestion job wrote relative to the UI's origin.

const thread = document.querySelector("#thread");
const form = document.querySelector("#ask");
const query = document.querySelector("#query");
const select = document.querySelector("#user");
const send = document.querySelector("#send");
let lastCustomer = null;

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `${response.status} ${response.statusText}`);
  }
  return response.json();
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Markdown the agent writes: paragraphs, "-" and "1." lists, **bold** and `code`.
// Built as DOM nodes, never as HTML, so nothing in an answer can run.
function inline(text) {
  const out = [];
  const pattern = /\*\*(.+?)\*\*|`([^`]+)`/g;
  let at = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > at) out.push(document.createTextNode(text.slice(at, match.index)));
    out.push(match[1] !== undefined ? el("strong", "", match[1]) : el("code", "", match[2]));
    at = match.index + match[0].length;
  }
  if (at < text.length) out.push(document.createTextNode(text.slice(at)));
  return out;
}

function markdown(text) {
  const nodes = [];
  for (const block of text.trim().split(/\n\s*\n/)) {
    const lines = block.split("\n").filter((l) => l.trim());
    const bullet = /^\s*[-*]\s+/;
    const numbered = /^\s*\d+[.)]\s+/;
    const kind = lines.every((l) => bullet.test(l)) ? "ul" : lines.every((l) => numbered.test(l)) ? "ol" : "p";
    const node = el(kind);
    if (kind === "p") {
      lines.forEach((line, i) => {
        if (i) node.append(el("br"));
        node.append(...inline(line));
      });
    } else {
      for (const line of lines) {
        const item = el("li");
        item.append(...inline(line.replace(kind === "ul" ? bullet : numbered, "")));
        node.append(item);
      }
    }
    nodes.push(node);
  }
  return nodes;
}

function scrollDown() {
  thread.scrollTo({ top: thread.scrollHeight, behavior: "smooth" });
}

// The ingestion job links each document to its page on the UI's origin; any
// other link, such as a javascript: one, is shown as the document's name only.
function linkTo(source) {
  let url = null;
  try {
    url = new URL(source.url, location.origin);
  } catch {}
  if (!url || url.origin !== location.origin) return el("span", "", source.doc_name);
  const link = el("a", "", source.doc_name);
  link.href = url.href;
  link.target = "_blank";
  link.rel = "noreferrer";
  return link;
}

function showSources(sources) {
  const list = document.querySelector("#sources");
  if (!sources.length) {
    list.replaceChildren(el("li", "muted", "No passages matched the question."));
    return;
  }
  list.replaceChildren(
    ...sources.map((s) => {
      const item = el("li");
      item.append(
        linkTo(s),
        el("span", "where", ` · page ${s.page} · paragraph ${s.offset + 1}`),
        el("span", "badge", s.score.toFixed(3)),
      );
      return item;
    }),
  );
}

function showEvents(events, customer) {
  document.querySelector("#events-who").textContent = customer ? `· customer ${customer}` : "";
  const body = document.querySelector("#events tbody");
  const row = (...cells) => {
    const tr = el("tr");
    cells.forEach((c) => tr.append(el("td", "", c)));
    return tr;
  };
  if (!events.length) {
    body.replaceChildren(row("No recent events", "", ""));
    return;
  }
  body.replaceChildren(
    ...events.map((e) =>
      row(
        new Date(e.event_time).toLocaleDateString(undefined, { day: "numeric", month: "short" }),
        e.event_type,
        e.product_name ?? "",
      ),
    ),
  );
}

// Clicking an answer shows its sources and events in the side panels.
function showDetails(message, reply, customer) {
  thread.querySelectorAll(".msg.agent.selected").forEach((m) => m.classList.remove("selected"));
  message.classList.add("selected");
  showSources(reply.sources ?? []);
  showEvents(reply.events ?? [], customer);
}

function addUser(text, customer) {
  if (lastCustomer !== null && lastCustomer !== customer) {
    thread.append(el("div", "note", `Now asking as customer ${customer}`));
  }
  lastCustomer = customer;
  const message = el("div", "msg user");
  const column = el("div");
  column.append(el("div", "bubble", text), el("div", "from", `customer ${customer}`));
  message.append(column);
  thread.append(message);
}

function addAgent() {
  const message = el("div", "msg agent");
  const bubble = el("div", "bubble");
  const typing = el("div", "typing");
  typing.append(el("span"), el("span"), el("span"));
  bubble.append(typing);
  message.append(el("div", "avatar", "H"), bubble);
  thread.append(message);
  return { message, bubble };
}

function answer({ message, bubble }, reply, customer, seconds) {
  bubble.replaceChildren(...markdown(reply.answer || "(no answer)"));
  const meta = el("div", "meta muted");
  const cited = (reply.sources ?? []).slice(0, 3);
  cited.forEach((s) => {
    const chip = linkTo(s);
    chip.className = "chip";
    chip.textContent = `${s.doc_name} p.${s.page}`;
    chip.addEventListener("click", (e) => e.stopPropagation());
    meta.append(chip);
  });
  meta.append(el("span", "", `${seconds.toFixed(1)} s`));
  bubble.append(meta);
  bubble.addEventListener("click", () => showDetails(message, reply, customer));
  showDetails(message, reply, customer);
}

async function ask(text) {
  const customer = select.value;
  if (!text.trim() || !customer) return;
  document.querySelector("#welcome")?.remove();
  addUser(text, customer);
  const pending = addAgent();
  scrollDown();
  query.value = "";
  resize();
  send.disabled = true;
  const started = performance.now();
  try {
    const reply = await request("api/ask", {
      method: "POST",
      body: JSON.stringify({ user_id: Number(customer), query: text }),
    });
    if (reply.error) throw new Error(reply.error);
    answer(pending, reply, customer, (performance.now() - started) / 1000);
  } catch (error) {
    pending.bubble.className = "bubble error";
    pending.bubble.textContent = `Sorry, the agent failed: ${error.message}`;
  } finally {
    send.disabled = false;
    query.focus();
    scrollDown();
  }
}

function resize() {
  query.style.height = "auto";
  query.style.height = `${Math.min(query.scrollHeight, 160)}px`;
}

async function loadUsers() {
  try {
    const users = await request("api/users");
    select.replaceChildren(
      ...users.map((id) => {
        const option = el("option", "", String(id));
        option.value = String(id);
        return option;
      }),
    );
    if (!users.length) select.replaceChildren(el("option", "", "none"));
  } catch (error) {
    select.replaceChildren(el("option", "", "error"));
    select.title = `Could not load customers: ${error.message}`;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!send.disabled) ask(query.value);
});
query.addEventListener("input", resize);
query.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});
document.querySelectorAll("#prompts .chip").forEach((chip) =>
  chip.addEventListener("click", () => {
    query.value = chip.textContent;
    form.requestSubmit();
  }),
);
document.querySelector("#new-chat").addEventListener("click", () => location.reload());

loadUsers();
query.focus();
