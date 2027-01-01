const MINUTE = 60 * 1000;
const RETRY_AFTER = MINUTE;

function show(id, text) {
  document.getElementById(id).textContent = text;
}

/** Make an element holding text or other elements. Text is never read as HTML. */
function make(className, ...children) {
  const element = document.createElement("div");
  element.className = className;
  element.append(...children);
  return element;
}

function fill(id, ...children) {
  document.getElementById(id).replaceChildren(...children);
}

function tick() {
  const now = new Date();
  show("clock", now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }));
  show("date", now.toLocaleDateString("en-GB", {
    weekday: "long", day: "numeric", month: "long",
  }));
  // Wait for the next full second, so the clock never drifts.
  setTimeout(tick, 1000 - now.getMilliseconds());
}

/** Keep one part of the page up to date. A problem only affects that part. */
async function keepUpdated(source, minutes, render, renderProblem, inGraph = false) {
  let failed = false;
  try {
    const data = await pywebview.api[source]();
    failed = Boolean(data.error);
    if (failed) {
      renderProblem(data.error);
    } else {
      render(data);
      if (inGraph) {
        graph.update(source, data);
      }
    }
  } catch (error) {
    console.error(source, error);
    failed = true;
    renderProblem("Something went wrong. I'll try again shortly.");
  }
  setTimeout(
    () => keepUpdated(source, minutes, render, renderProblem),
    failed ? RETRY_AFTER : minutes * MINUTE,
  );
}

function renderWeather(weather) {
  const rain = weather.rain_chance_percent;
  show("temperature", `${weather.now.temperature_c}°C`);
  show("conditions", `${weather.now.conditions} · ${weather.city}`);
  show(
    "forecast",
    `High ${weather.high_c}° · Low ${weather.low_c}°` +
      (rain === null ? "" : ` · Rain ${rain}%`),
  );
}

function renderWeatherProblem(problem) {
  show("temperature", "--");
  show("conditions", problem);
  show("forecast", "");
}

function eventTime(event) {
  if (event.all_day) {
    return "All day";
  }
  if (!event.start) {
    return `Until ${event.end}`; // started before today
  }
  return event.end ? `${event.start}–${event.end}` : event.start;
}

function renderEvents({ events, warning }) {
  const rows = events.map((event) =>
    make("row", make("label", eventTime(event)), make("", event.title)),
  );
  if (!rows.length && !warning) {
    rows.push(make("dim", "Nothing planned"));
  }
  if (warning) {
    rows.push(make("dim", warning));
  }
  fill("events", ...rows);
}

function renderTasks({ open, top }) {
  show("task-count", open);
  const rows = top.map((task) => make("row", make("label", "▫"), make("", task)));
  fill("tasks", ...(rows.length ? rows : [make("dim", "All done")]));
}

function renderJobs(jobs) {
  const waiting = jobs.waiting_for_user;
  const since = new Date(`${jobs.since}T00:00`).toLocaleDateString("en-GB", {
    day: "numeric", month: "short",
  });
  const stats = (...pairs) =>
    make("stats", ...pairs.map(([label, value]) =>
      make("stat", make("", label), make("number", value)),
    ));
  fill(
    "jobs",
    make("dim", `Since ${since}`),
    stats(
      ["New jobs", jobs.new_jobs_found],
      ["New replies", jobs.new_replies.length],
      ["New rejections", jobs.new_rejections.length],
    ),
    make("dim", "In total"),
    stats(
      ["Applied", jobs.total_applied],
      ["Replies to handle", waiting.replies_to_handle.length],
      ["Ready to send", waiting.ready_to_send.length],
      ["Good fits open", waiting.good_fit_open_jobs],
    ),
    ...(waiting.best_open_jobs.length ? [make("dim", "Best open jobs")] : []),
    ...waiting.best_open_jobs.map((job) =>
      make("row", make("label", job.fit), make("", job.company)),
    ),
  );
}

/** Say when a value is from: the time today, or the date before that. */
function whenOf(timestamp) {
  const when = new Date(timestamp * 1000);
  return when.toDateString() === new Date().toDateString()
    ? when.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
    : when.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** Draw an index's day. The dotted line is where it closed the day before. */
function drawLine({ values, previous_close: before, progress }) {
  const [width, height] = [100, 30]; // stretched to fit by the style sheet
  const low = Math.min(before, ...values);
  const high = Math.max(before, ...values);
  const y = (value) => (height - 1 - ((value - low) / (high - low || 1)) * (height - 2)).toFixed(1);
  const x = (i) => ((i / (values.length - 1)) * progress * width).toFixed(1);
  const line = values.map((value, i) => `${x(i)} ${y(value)}`).join("L");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  for (const [name, d] of [
    ["before", `M0 ${y(before)}H${width}`],
    ["area", `M0 ${y(before)}L${line}V${y(before)}Z`],
    ["line", `M${line}`],
  ]) {
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("class", name);
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function renderMarkets({ indices, warning }) {
  const rows = indices.map(({ name, value, change_percent: change, timestamp, line }) => {
    if (value === undefined) {
      return make("index", make("", name), make("dim", "No data"));
    }
    const rounded = Number(change.toFixed(2));
    const direction = rounded > 0 ? "up" : rounded < 0 ? "down" : "dim";
    const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
    return make(
      "index",
      make("", name, make("dim", whenOf(timestamp))),
      make(`chart ${direction}`, ...(line ? [drawLine(line)] : [])),
      make(
        "price",
        value.toLocaleString("en-GB", {
          minimumFractionDigits: 2, maximumFractionDigits: 2,
        }),
        make(direction, `${sign}${Math.abs(rounded).toFixed(2)}%`),
      ),
    );
  });
  fill("markets", ...rows, ...(warning ? [make("dim", warning)] : []));
}

const conversation = document.getElementById("conversation");
const talkButton = document.getElementById("talk");
const messageBox = document.getElementById("message");
const statusLines = { offline: "Chat is offline" };
let state = "offline";
let ready = false; // whether Jarvis can take a message
let reply = null; // the message Jarvis is in the middle of writing
let press = 0; // counts Talk presses, so Python can match each release
let talking = false;

function addMessage(kind, speaker, text) {
  const words = make("", text);
  conversation.append(make(`message ${kind}`, make("speaker", speaker), words));
  return words;
}

const receivers = {
  user: ({ text }) => addMessage("user", "You", text),
  text({ text }) {
    reply ??= addMessage("jarvis", "Jarvis", "");
    reply.append(text);
  },
  problem({ text }) {
    reply = null;
    addMessage("problem", "Notice", text);
  },
  end() {
    reply = null;
  },
  clear: () => conversation.replaceChildren(),
  status({ lines }) {
    Object.assign(statusLines, lines);
    show("status", statusLines[state]);
  },
  tool: ({ name, running }) => graph.use(name, running),
  state(event) {
    ({ state, ready } = event);
    document.body.dataset.state = state;
    ring.setState(state);
    show("status", statusLines[state]);
    talkButton.disabled = !ready && !talking;
    document.getElementById("send").disabled = !ready;
    document.getElementById("interrupt").disabled = !event.interruptible;
  },
};

/** Called by Python whenever something happens in the conversation. */
function receive(event) {
  if (event.type === "sound") {
    ring.hear(event.bands); // many times a second, so kept short
    return;
  }
  const { scrollHeight, scrollTop, clientHeight } = conversation;
  const atEnd = scrollHeight - scrollTop - clientHeight < 40;
  receivers[event.type](event);
  // Don't pull the user back down while they are reading earlier messages.
  if (atEnd || event.type === "user") {
    conversation.scrollTop = conversation.scrollHeight;
  }
}

function startTalking() {
  if (ready && !talking) {
    talking = true;
    pywebview.api.talk(++press);
  }
}

function stopTalking() {
  if (talking) {
    talking = false;
    pywebview.api.release(press);
  }
}

async function sendMessage(event) {
  event.preventDefault();
  const text = messageBox.value.trim();
  if (!text || !ready) {
    return;
  }
  messageBox.value = "";
  const accepted = await pywebview.api.send(text);
  if (!accepted && !messageBox.value) {
    messageBox.value = text;
  }
}

talkButton.addEventListener("pointerdown", (event) => {
  if (event.button === 0) {
    talkButton.setPointerCapture(event.pointerId);
    startTalking();
  }
});
talkButton.addEventListener("lostpointercapture", stopTalking);
// Space talks unless something has been typed, when it is just a space.
document.addEventListener("keydown", (event) => {
  if (event.code !== "Space" || (event.target === messageBox && messageBox.value)) {
    return;
  }
  event.preventDefault();
  if (!event.repeat) {
    startTalking();
  }
});
document.addEventListener("keyup", (event) => {
  if (event.code === "Space") {
    if (event.target !== messageBox) {
      event.preventDefault(); // a focused button would be clicked
    }
    stopTalking();
  }
});
window.addEventListener("blur", stopTalking);
window.addEventListener("resize", () => {
  conversation.scrollTop = conversation.scrollHeight;
});
document.getElementById("bar").addEventListener("submit", sendMessage);
document.getElementById("interrupt").addEventListener("click", () => {
  pywebview.api.interrupt();
});

const graphButton = document.getElementById("graph-toggle");

function showGraph(on) {
  graphButton.setAttribute("aria-pressed", on);
  graph.show(on);
}

graphButton.addEventListener("click", () => {
  const on = graphButton.getAttribute("aria-pressed") !== "true";
  showGraph(on);
  pywebview.api.remember_graph(on);
});

function start() {
  pywebview.api.start();
  const problemIn = (id) => (problem) => fill(id, make("dim", problem));
  keepUpdated("weather", 15, renderWeather, renderWeatherProblem);
  keepUpdated("events", 10, renderEvents, problemIn("events"), true);
  keepUpdated("tasks", 10, renderTasks, (problem) => {
    show("task-count", "");
    problemIn("tasks")(problem);
  }, true);
  keepUpdated("jobs", 10, renderJobs, problemIn("jobs"), true);
  keepUpdated("markets", 5, renderMarkets, problemIn("markets"));
  pywebview.api.graph_wanted().then(showGraph);
  pywebview.api.tools().then((tools) => graph.update("tools", tools));
}

tick();
window.addEventListener("pywebviewready", start);
