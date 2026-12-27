// The Genie web page. Text from the server is only ever added with textContent, never as HTML.

const $ = (id) => document.getElementById(id);
const rupees = (amount) => `₹${amount.toLocaleString("en-IN")}`;
const STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const FINISHED = ["DELIVERED", "CANCELLED"];
const YES = "Yes, place the order";

let token = localStorage.getItem("twiggy-token");
let session = new AbortController(); // stops live updates on log out
let busy = false;
let speakReplies = false;
let spoken = false; // the message box holds something the user said

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

function button(text, className, onclick) {
  const node = el("button", className, text);
  node.type = "button";
  node.onclick = onclick;
  return node;
}

// ---------- Talking to the server ----------

async function api(path, { method = "GET", body, signal } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body && !(body instanceof Blob)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const response = await fetch(path, { method, headers, signal, body });
  if (response.ok) return response;
  if (response.status === 401 && token) logOut();
  const { detail } = await response.json().catch(() => ({}));
  const message = Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : detail;
  throw new Error(message || "Something went wrong. Please try again.");
}

// EventSource can't send a login token, so the stream is read by hand.
async function* events(path, options) {
  const response = await api(path, options);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) {
      const lines = part.split("\n");
      const name = lines.find((line) => line.startsWith("event: "))?.slice(7);
      const data = lines.filter((line) => line.startsWith("data: ")).map((line) => line.slice(6));
      if (name) yield { name, data: JSON.parse(data.join("\n")) };
    }
  }
}

// ---------- Chat ----------

function show(node) {
  $("log").append(node);
  scrollDown();
  return node;
}

function scrollDown() {
  $("log").scrollTop = $("log").scrollHeight;
}

// Handles paragraphs, "- " lists and **bold**, which is all Genie uses.
function format(text) {
  const inline = (line) =>
    line.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? el("strong", "", part) : part));
  const nodes = [];
  for (const line of text.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const item = line.match(/^[-*•] (.*)/);
    if (!item) nodes.push(el("p", "", ...inline(line)));
    else {
      if (nodes.at(-1)?.tagName !== "UL") nodes.push(el("ul"));
      nodes.at(-1).append(el("li", "", ...inline(item[1])));
    }
  }
  return nodes;
}

const say = (who, text) => show(el("div", `bubble ${who}`, ...format(text)));

async function send(text) {
  text = text.trim();
  if (!text || busy) return;
  setBusy(true);
  $("message").value = "";
  $("chips").replaceChildren();
  say("me", text);
  const typing = show(el("p", "typing", "Genie is thinking"));
  let bubble, steps, written = "", reply = "";
  const calls = {};

  const handle = {
    text({ text }) {
      if (!bubble) {
        bubble = el("div", "bubble genie");
        typing.before(bubble);
        steps = null;
      }
      written += text;
      reply += text;
      bubble.replaceChildren(...format(written));
    },
    tool({ id, label }) {
      bubble = null;
      written = "";
      if (!steps) typing.before((steps = el("ul", "steps")));
      calls[id] = el("li", "", el("b", "", label));
      steps.append(calls[id]);
    },
    tool_result({ id, ok, summary }) {
      calls[id].append(el("span", "", ` · ${summary}`));
      if (!ok) calls[id].classList.add("failed");
    },
    waiting({ seconds }) {
      typing.textContent = `The free AI model is at its limit. Trying again in ${seconds} seconds`;
    },
    cart: showCart,
    preview(preview) { typing.before(previewCard(preview)); },
    order(order) { trackOrder(order, typing); },
    error({ message }) { typing.before(el("p", "error", message)); },
    done({ seconds, tool_calls }) {
      const tools = `${tool_calls} tool call${tool_calls === 1 ? "" : "s"}`;
      typing.before(el("p", "note", `${seconds} s · ${tools}`));
    },
  };
  try {
    for await (const { name, data } of events("/api/chat", { method: "POST", body: { message: text }, signal: session.signal })) {
      if (name !== "waiting") typing.textContent = "Genie is thinking";
      handle[name]?.(data);
      scrollDown();
    }
    if (speakReplies) speak(reply);
  } catch (error) {
    if (error.name !== "AbortError") handle.error({ message: error.message });
  } finally {
    typing.remove();
    setBusy(false);
  }
}

function setBusy(value) {
  busy = value;
  for (const node of document.querySelectorAll("#send, #new-chat, #cart button, .preview button")) {
    node.disabled = value;
  }
  if (!value) $("message").focus();
}

// ---------- Cart and preview ----------

function itemTable(items, total) {
  const table = el("table", "lines");
  for (const item of items) {
    table.append(el("tr", "", el("td", "", `${item.quantity} × ${item.name}`), el("td", "", rupees(item.line_total))));
  }
  table.append(el("tr", "", el("td", "", "Total"), el("td", "", rupees(total))));
  return table;
}

function retirePreviews() {
  for (const card of document.querySelectorAll(".preview:not(.old)")) {
    card.classList.add("old");
    card.querySelector(".actions")?.remove();
  }
}

function previewCard({ cart, address, needs_high_value_confirmation: big }) {
  retirePreviews();
  const yes = button(YES, "primary", () => send(YES));
  yes.disabled = busy;
  return el(
    "div", "card preview",
    el("h3", "", cart.restaurant.name),
    itemTable(cart.items, cart.total),
    el("p", "sub", `To ${address} · about ${cart.eta_minutes} min`),
    ...cart.warnings.map((text) => el("p", "warning", text)),
    ...(big ? [el("p", "warning", "Above ₹2,000, so Genie will ask you twice.")] : []),
    el("div", "actions", yes),
  );
}

function showCart(cart) {
  $("cart").parentElement.classList.toggle("empty", !cart.items.length);
  // A changed cart makes the preview on screen out of date.
  retirePreviews();
  if (!cart.items.length) {
    $("cart").replaceChildren(el("p", "hint", "Nothing here yet. Ask Genie for something tasty."));
    return;
  }
  const table = itemTable(cart.items, cart.total);
  cart.items.forEach((item, row) => {
    const change = (text, label, quantity) => {
      const node = button(text, "", () => setQuantity(item.dish_id, quantity));
      node.ariaLabel = `${label} ${item.name}`;
      node.disabled = busy;
      return node;
    };
    table.rows[row].cells[0].replaceChildren(
      item.name, el("br"),
      el("span", "amount", change("−", "One less", item.quantity - 1), String(item.quantity), change("+", "One more", item.quantity + 1)),
    );
  });
  $("cart").replaceChildren(
    el("p", "sub", `${cart.restaurant.name} · about ${cart.eta_minutes} min`),
    table,
    ...[...cart.problems, ...cart.warnings].map((text) => el("p", "warning", text)),
  );
}

async function setQuantity(dish, quantity) {
  try {
    showCart(await (await api(`/api/cart/items/${dish}`, { method: "PUT", body: { quantity } })).json());
  } catch (error) {
    show(el("p", "error", error.message));
  }
}

// ---------- Live order tracking ----------

function trackOrder(order, before) {
  const old = $(order.order_id);
  const card = orderCard(order);
  if (old) return old.replaceWith(card);
  if (before) before.before(card);
  else show(card);
  if (!FINISHED.includes(order.status)) follow(order.order_id, session.signal);
}

function orderCard(order) {
  const steps = el("ol", "progress");
  const reached = Object.fromEntries(order.history.map(({ status, at }) => [status, at]));
  for (const status of STATUSES) {
    const name = status.replaceAll("_", " ").toLowerCase();
    const time = reached[status] && new Date(reached[status]).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
    const step = el("li", reached[status] ? "reached" : "", name[0].toUpperCase() + name.slice(1), ...(time ? [el("br"), time] : []));
    if (status === order.status) step.classList.add("now");
    steps.append(step);
  }
  const card = el(
    "div", "card order",
    el("h3", "", order.restaurant_name),
    el("p", "sub", order.order_id),
    itemTable(order.items, order.total),
    order.status === "CANCELLED" ? el("p", "error", "Cancelled") : steps,
  );
  card.id = order.order_id;
  if (order.can_cancel) card.append(el("div", "actions", button("Cancel order", "", () => cancel(order.order_id))));
  return card;
}

async function cancel(id) {
  if (!confirm("Cancel this order?")) return;
  try {
    trackOrder(await (await api(`/api/orders/${id}/cancel`, { method: "POST" })).json());
  } catch (error) {
    show(el("p", "error", error.message));
  }
}

async function follow(id, signal) {
  let status;
  while (!FINISHED.includes(status) && !signal.aborted) {
    try {
      for await (const { name, data } of events(`/api/orders/${id}/events`, { signal })) {
        if (name === "error") return;
        const isNews = status && data.status !== status;
        status = data.status;
        $(id)?.replaceWith(orderCard(data));
        if (isNews && status === "OUT_FOR_DELIVERY") say("genie", `Your food from ${data.restaurant_name} is out for delivery.`);
        if (isNews && status === "DELIVERED") say("genie", `Delivered! Enjoy your food from ${data.restaurant_name}.`);
      }
    } catch {
      if (signal.aborted) return;
    }
    await new Promise((resolve) => setTimeout(resolve, 2000)); // the connection dropped
  }
}

// ---------- Voice ----------

// The page records, and the server turns the recording into text. The browser's own speech service
// would need no server, but only Chrome and Edge have one.
const LONGEST_RECORDING = 29_000; // the server accepts 30 seconds
const MIC_PROBLEMS = {
  NotAllowedError: "Your browser is blocking the microphone. Allow it from the icon beside the address, then try again.",
  NotFoundError: "No microphone found. Please connect one, or type your order.",
  NotReadableError: "Another app is using the microphone. Close it and try again.",
};
let recorder = null;

async function record() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  recorder = new MediaRecorder(stream);
  const pieces = [];
  const stopped = new Promise((resolve) => (recorder.onstop = resolve));
  recorder.ondataavailable = ({ data }) => pieces.push(data);
  const stop = () => recorder.state === "recording" && recorder.stop();
  const timer = setTimeout(stop, LONGEST_RECORDING);
  session.signal.addEventListener("abort", stop); // logging out
  recorder.start();
  $("mic").ariaPressed = "true";
  const hint = show(el("p", "typing", "Listening. Tap the microphone again when you're done"));
  await stopped;
  clearTimeout(timer);
  hint.remove();
  $("mic").ariaPressed = "false";
  for (const track of stream.getTracks()) track.stop();
  return new Blob(pieces);
}

// Browsers record in different formats, so everything becomes 16-bit WAV at 16,000 samples a second.
async function toWav(blob) {
  const RATE = 16_000;
  const sound = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(await blob.arrayBuffer());
  const samples = sound.getChannelData(0);
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const write = (at, text) => [...text].forEach((letter, i) => view.setUint8(at + i, letter.charCodeAt(0)));
  write(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  write(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // plain samples
  view.setUint16(22, 1, true); // one channel
  view.setUint32(24, RATE, true);
  view.setUint32(28, RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  write(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((value, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, value)) * 32767, true));
  return new Blob([view], { type: "audio/wav" });
}

async function listen() {
  if (recorder) return recorder.state === "recording" && recorder.stop();
  if (busy) return;
  speechSynthesis.cancel();
  const { signal } = session;
  let note;
  setBusy(true);
  try {
    const recording = await record();
    if (signal.aborted) return;
    note = show(el("p", "typing", "Writing down what you said"));
    const { text } = await (await api("/api/voice", { method: "POST", body: await toWav(recording), signal })).json();
    if (text) {
      // Not sent automatically: a misheard "yes" could place an order.
      $("message").value = text;
      spoken = true;
    } else show(el("p", "error", "I couldn't hear anything. Check that the right microphone is on, then try again."));
  } catch (error) {
    if (error.name !== "AbortError") show(el("p", "error", MIC_PROBLEMS[error.name] ?? error.message));
  } finally {
    note?.remove();
    recorder = null;
    setBusy(false);
  }
}

if (navigator.mediaDevices && window.MediaRecorder) {
  $("mic").hidden = false;
  $("mic").onclick = listen;
}

function speak(text) {
  const words = new SpeechSynthesisUtterance(text.replaceAll(/[*_#]|^- /gm, ""));
  words.lang = /[\u0900-\u097F]/.test(text) ? "hi-IN" : "en-IN";
  speechSynthesis.speak(words);
}

// ---------- Logging in and starting up ----------

function suggestions() {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 11) return ["A light breakfast under ₹150", "Masala dosa, please", "Something nice"];
  if (hour >= 11 && hour < 16) return ["A quick lunch within 30 minutes", "Something spicy under ₹300", "Kuch halka khana hai"];
  if (hour >= 16 && hour < 19) return ["Evening snacks under ₹200", "Kuch chatpata khila do", "A dessert under ₹150"];
  return ["Dinner for two under ₹600", "Something spicy under ₹300", "Kuch teekha khana hai, 250 ke andar"];
}

async function start() {
  const me = await (await api("/api/me")).json();
  const [chat, cart, orders] = await Promise.all(
    ["/api/chat", "/api/cart", "/api/orders"].map(async (path) => (await api(path)).json()),
  );
  $("welcome").hidden = true;
  $("app").hidden = false;
  const allergies = me.allergens.length ? `no ${me.allergens.join(", ").replaceAll("_", " ")}` : "no allergies";
  $("profile").textContent = `${me.name} · ${me.city} · ${me.diet} · ${allergies}`;
  $("log").replaceChildren();
  say("genie", `Hi! What would you like to eat? I'll only suggest food that fits your profile.`);
  for (const { role, text } of chat.lines) say(role === "user" ? "me" : "genie", text);
  showCart(cart);
  if (chat.pending) show(previewCard(chat.pending));
  if (orders[0] && !FINISHED.includes(orders[0].status)) trackOrder(orders[0]);
  if (!chat.lines.length) $("chips").replaceChildren(...suggestions().map((text) => button(text, "", () => send(text))));
  $("message").focus();
}

function logOut() {
  session.abort();
  session = new AbortController();
  token = null;
  localStorage.removeItem("twiggy-token");
  $("app").hidden = true;
  $("welcome").hidden = false;
}

function useTab(name) {
  $("form-error").textContent = "";
  for (const tab of document.querySelectorAll("[role=tab]")) {
    tab.ariaSelected = String(tab.dataset.form === name);
    $(tab.dataset.form).hidden = tab.dataset.form !== name;
  }
}

async function logIn(event, path, budgetName) {
  event.preventDefault();
  const form = new FormData(event.target);
  const body = Object.fromEntries(form);
  if (budgetName) {
    delete body.budget;
    body.allergens = form.getAll("allergens");
    if (form.get("budget")) body[budgetName] = Number(form.get("budget"));
  }
  try {
    ({ token } = await (await api(path, { method: "POST", body })).json());
    localStorage.setItem("twiggy-token", token);
    await start();
  } catch (error) {
    $("form-error").textContent = error.message;
  }
}

for (const place of document.querySelectorAll("[data-profile]")) {
  place.append($("profile-fields").content.cloneNode(true));
}
for (const tab of document.querySelectorAll("[role=tab]")) tab.onclick = () => useTab(tab.dataset.form);
$("demo").onsubmit = (event) => logIn(event, "/api/eval/token", "budget");
$("login").onsubmit = (event) => logIn(event, "/api/auth/login");
$("signup").onsubmit = (event) => logIn(event, "/api/auth/signup", "default_budget");
$("log-out").onclick = logOut;
$("composer").onsubmit = (event) => {
  event.preventDefault();
  speakReplies = spoken;
  spoken = false;
  send($("message").value);
};
$("new-chat").onclick = async () => {
  try {
    await api("/api/chat", { method: "DELETE" });
    await start();
  } catch (error) {
    show(el("p", "error", error.message));
  }
};

if (token) start().catch(() => ($("welcome").hidden = false)); // a bad token has already been logged out
else $("welcome").hidden = false;
