/* The knowledge graph: dim dots drifting behind the rest of the dashboard.

   It shows what the panels have already loaded. The force-graph library runs the
   physics and draws, but only when asked to here, which keeps it to 30 frames a
   second. Like the ring, it stops by itself while the window is hidden. The
   mouse only reaches dots that nothing else on the page covers. */

function createGraph() {
  const MOST_DOTS = 100;
  const MOST_TASKS = 30;
  const MOST_EVENTS = 10;
  const FRAME = 1000 / 30; // milliseconds
  const FADE = 2000; // milliseconds a tool glows after it is used
  const REACH = 12; // pixels from a dot that still count as pointing at it
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  // Where each hub likes to be, as an angle around the ring. 0 is to the right.
  const HUBS = {
    jobs: { name: "Jobs", angle: -0.35 },
    events: { name: "Calendar", angle: -1.75 },
    tasks: { name: "To-Dos", angle: -2.65 },
    tools: { name: "Tools", angle: 2.75 },
  };

  const element = document.getElementById("graph");
  const label = document.getElementById("dot-label");
  const details = document.getElementById("dot-details");
  const loaded = {}; // the latest data from each source that has worked
  const dots = new Map(); // by id, so a dot keeps its place when data changes
  const space = { ring: 0, left: 0, right: 0, top: 0, bottom: 0, edge: 0, chat: 0 };
  const uses = new Map(); // by tool dot: how many are running, and when one last ended
  let shown = ""; // the ids in the graph now
  let time = 0; // seconds of drifting
  let last = 0;
  let running = 0; // the next animation frame, or 0 while turned off
  let mouse = null; // where it is over the graph, from the centre
  let hovered = null;
  let selected = null; // the dot whose details are open

  /** Measure the empty space, from the centre of the window. */
  function measure() {
    const [width, height] = [window.innerWidth, window.innerHeight];
    const box = (selector) => document.querySelector(selector).getBoundingClientRect();
    space.ring = 0.49 * box("#ring").width; // out to the scales beside the ring
    space.left = box(".side.left").right - width / 2;
    space.right = box(".side.right").left - width / 2;
    space.top = -height / 2;
    space.bottom = box("#bar").top - height / 2;
    space.edge = width / 2;
    space.chat = box("#conversation").top - height / 2;
    view.width(width).height(height);
  }

  function homeOf(hub) {
    const angle = HUBS[hub].angle + 0.25 * Math.sin(time / 25 + HUBS[hub].angle);
    const across = Math.max(space.ring + 30, (space.ring + space.right) / 2);
    return [across * Math.cos(angle), (space.ring + 35) * Math.sin(angle)];
  }

  /** Push the dots gently: a slow drift, out of the ring, away from the panels. */
  function steer() {
    const drift = calm.matches ? 0 : 0.035;
    for (const dot of dots.values()) {
      if (dot.kind === "hub") {
        const [x, y] = homeOf(dot.hub);
        dot.vx += (x - dot.x) * 0.01;
        dot.vy += (y - dot.y) * 0.01;
      }
      dot.vx += drift * Math.sin(time * dot.pace + dot.phase);
      dot.vy += drift * Math.cos(time * dot.pace * 0.8 + dot.phase * 2);

      const distance = Math.hypot(dot.x, dot.y) || 1;
      const inside = space.ring + dot.size + 6 - distance;
      if (inside > 0) {
        dot.vx += (dot.x / distance) * inside * 0.2;
        dot.vy += (dot.y / distance) * inside * 0.2;
      }
      if (dot.x > space.left && dot.x < space.right) { // above the chat
        dot.vy -= 0.03 * Math.max(0, dot.y - space.chat + 12);
      }
      // Dots may wander behind the panels, but are drawn back out.
      dot.vx += 0.03 * (Math.max(0, space.left + 10 - dot.x) - Math.max(0, dot.x - space.right + 10));
      dot.vx += 0.2 * (Math.max(0, 8 - space.edge - dot.x) - Math.max(0, dot.x - space.edge + 8));
      dot.vy += 0.2 * (Math.max(0, space.top + 8 - dot.y) - Math.max(0, dot.y - space.bottom + 8));
    }
  }

  /** List the dots and lines to show, with the best jobs filling what is left. */
  function gather() {
    const nodes = [];
    const links = [];
    const add = (id, parent, details) => {
      nodes.push({ id, ...details });
      if (parent) {
        links.push({ source: parent, target: id });
      }
    };
    for (const [hub, { name }] of Object.entries(HUBS)) {
      if (loaded[hub]) {
        add(hub, null, { hub, kind: "hub", name, size: 4.5 });
      }
    }
    for (const { name, description } of loaded.tools ?? []) {
      add(`tool:${name}`, "tools", { hub: "tools", kind: "tool", name, description, size: 2.6 });
    }
    (loaded.events?.events ?? []).slice(0, MOST_EVENTS).forEach((event, i) => {
      add(`event:${i}:${event.title}`, "events", {
        hub: "events", kind: "event", name: event.title, event, size: 2.4,
      });
    });
    (loaded.tasks?.top ?? []).slice(0, MOST_TASKS).forEach((name, i) => {
      add(`task:${i}:${name}`, "tasks", { hub: "tasks", kind: "task", name, size: 2 });
    });
    const companies = new Set();
    for (const job of loaded.jobs?.open_jobs ?? []) { // the best fit comes first
      const company = `company:${job.company}`;
      const isNew = !companies.has(company);
      if (nodes.length + 1 + isNew > MOST_DOTS) {
        continue;
      }
      if (isNew) {
        companies.add(company);
        add(company, "jobs", { hub: "jobs", kind: "company", name: job.company, size: 1.6 });
      }
      add(`job:${job.id}`, company, {
        hub: "jobs", kind: "job", name: job.title, job,
        size: 1.2 + 0.32 * job.fit, // the better the fit, the bigger
      });
    }
    return { nodes, links };
  }

  /** Put a new dot near its hub. Known dots stay where they are. */
  function place(node) {
    const known = dots.get(node.id);
    if (known) {
      return Object.assign(known, node);
    }
    const [x, y] = homeOf(node.hub);
    const spread = () => (Math.random() - 0.5) * 120;
    return {
      ...node,
      x: x + spread(),
      y: y + spread(),
      phase: Math.random() * 2 * Math.PI,
      pace: 0.15 + 0.2 * Math.random(),
      // Uneven lines spread the dots out. Tools stay close, where they are seen.
      reach: node.kind === "tool" ? 35 + 40 * Math.random() : 40 + 260 * Math.random(),
    };
  }

  function update(source, data) {
    loaded[source] = data;
    const { nodes, links } = gather();
    const placed = nodes.map(place);
    dots.clear();
    placed.forEach((dot) => dots.set(dot.id, dot));
    const ids = nodes.map(({ id }) => id).join("\n");
    if (ids !== shown) {
      shown = ids;
      view.graphData({ nodes: placed, links });
    }
    if (selected && !dots.has(selected.id)) {
      closeDetails();
    }
  }

  /** Note that Jarvis has started or finished using a tool. */
  function use(name, running) {
    const id = `tool:${name}`;
    const count = (uses.get(id)?.count ?? 0) + (running ? 1 : -1);
    uses.set(id, { count: Math.max(count, 0), ended: performance.now() });
  }

  /** Return how brightly a dot glows: 1 while in use, then fading to 0. */
  function glowOf(dot) {
    const used = uses.get(dot.id);
    if (!used) {
      return 0;
    }
    return used.count ? 1 : Math.max(0, 1 - (performance.now() - used.ended) / FADE);
  }

  /** Surround a dot in use with light. A gradient is far cheaper than a blur. */
  function drawGlow(dot, context) {
    const glow = glowOf(dot);
    const radius = 9 * dot.size;
    const light = context.createRadialGradient(dot.x, dot.y, 0, dot.x, dot.y, radius);
    light.addColorStop(0, `rgb(155 232 255 / ${0.9 * glow})`);
    light.addColorStop(0.3, `rgb(95 212 255 / ${0.4 * glow})`);
    light.addColorStop(1, "rgb(95 212 255 / 0)");
    context.fillStyle = light;
    context.beginPath();
    context.arc(dot.x, dot.y, radius, 0, 2 * Math.PI);
    context.fill();
  }

  /** Return the dot nearest to the mouse, if it is close enough. */
  function dotUnderMouse() {
    let nearest = null;
    let best = REACH;
    for (const dot of mouse ? dots.values() : []) {
      const distance = Math.hypot(dot.x - mouse.x, dot.y - mouse.y) - dot.size;
      if (distance < best) {
        [nearest, best] = [dot, distance];
      }
    }
    return nearest;
  }

  /** Dots drift, so this is checked every frame, not only when the mouse moves. */
  function point() {
    hovered = dotUnderMouse();
    element.classList.toggle("pointing", Boolean(hovered));
    label.hidden = !hovered || hovered === selected;
    if (!label.hidden) {
      label.textContent = hovered.name;
      moveBeside(label, hovered);
    }
  }

  /** Put an element next to a dot, on whichever side keeps it in the window. */
  function moveBeside(item, dot) {
    const [x, y] = [dot.x + window.innerWidth / 2, dot.y + window.innerHeight / 2];
    const { offsetWidth: width, offsetHeight: height } = item;
    const left = x + 14 + width > window.innerWidth - 8 ? x - 14 - width : x + 14;
    const top = Math.min(Math.max(y - height / 2, 8), window.innerHeight - height - 8);
    item.style.transform = `translate(${Math.max(left, 8)}px, ${top}px)`;
  }

  /** Return what kind of dot it is, and the facts to list under its name. */
  function describe(dot) {
    const jobs = [...dots.values()].filter(({ kind }) => kind === "job");
    const titlesAt = (company) =>
      jobs.filter(({ job }) => job.company === company).map(({ name }) => name);
    const shownOf = (kind, total) =>
      `Showing ${[...dots.values()].filter((other) => other.kind === kind).length} of ${total}`;
    switch (dot.kind) {
      case "job":
        return ["Job", [
          dot.job.company,
          dot.job.fit ? `Fit ${dot.job.fit} out of 10` : "Not scored yet",
          dot.job.found && `Found ${dot.job.found}`,
        ]];
      case "company":
        return ["Company", titlesAt(dot.name)];
      case "event":
        return ["Today", [eventTime(dot.event)]]; // from hud.js
      case "task":
        return ["To-do", []];
      case "tool": // the rest of the description is guidance for the model
        return ["Tool", [dot.description.split(/(?<=\.)\s/)[0]]];
      default:
        return ["Group", {
          jobs: () => [`${shownOf("job", loaded.jobs.open_jobs.length)} open jobs, best fit first`],
          tasks: () => [`${shownOf("task", loaded.tasks.top.length)} open tasks`],
          events: () => [`${shownOf("event", loaded.events.events.length)} events today`],
          tools: () => [`${loaded.tools.length} tools Jarvis can use`],
        }[dot.hub]()];
    }
  }

  function openDetails(dot) {
    selected = dot;
    const [kind, facts] = describe(dot);
    document.getElementById("dot-kind").textContent = kind;
    document.getElementById("dot-name").textContent = dot.name;
    document.getElementById("dot-facts").replaceChildren(
      ...facts.filter(Boolean).map((fact) => {
        const line = document.createElement("p");
        line.textContent = fact;
        return line;
      }),
    );
    details.hidden = false;
    details.scrollTop = 0;
    moveBeside(details, dot);
  }

  function closeDetails() {
    selected = null;
    details.hidden = true;
  }

  function show(on) {
    element.hidden = !on;
    if (on && !running) {
      measure();
      running = requestAnimationFrame(frame);
    } else if (!on) {
      cancelAnimationFrame(running);
      running = 0;
      mouse = null;
      point();
      closeDetails();
    }
  }

  function frame(now) {
    running = requestAnimationFrame(frame);
    if (now - last < FRAME - 4) {
      return;
    }
    time += Math.min((now - last) / 1000, 0.1);
    last = now;
    view.resumeAnimation(); // draws one frame straight away
    view.pauseAnimation();
    point();
  }

  const view = new ForceGraph(element)
    .pauseAnimation()
    .enablePointerInteraction(false)
    .enableNodeDrag(false)
    .minZoom(1) // one unit is always one pixel, with 0, 0 at the centre
    .maxZoom(1)
    .nodeRelSize(1)
    .nodeVal((dot) => dot.size ** 2)
    .nodeColor((dot) => {
      if (dot === hovered || dot === selected) {
        return "#d8f5ff";
      }
      const glow = glowOf(dot);
      if (glow) {
        return `rgb(216 245 255 / ${0.3 + 0.7 * glow})`;
      }
      return dot.kind === "hub" ? "#5fd4ff80" : "#5fd4ff4d";
    })
    .nodeCanvasObjectMode((dot) => (glowOf(dot) ? "before" : undefined))
    .nodeCanvasObject(drawGlow)
    .linkColor(({ target }) => `rgb(95 212 255 / ${0.14 + 0.86 * glowOf(target)})`)
    .linkWidth(({ target }) => 0.6 + 1.6 * glowOf(target))
    .cooldownTime(Infinity) // never settles completely
    .d3AlphaDecay(0) // the same gentle forces all the time
    .d3Force("center", null)
    .d3Force("steer", steer)
    .onRenderFramePre((context) => {
      // Lines pass behind the ring without showing inside it.
      context.save();
      context.beginPath();
      context.rect(-space.edge, space.top, 2 * space.edge, -2 * space.top);
      context.arc(0, 0, space.ring, 0, 2 * Math.PI);
      context.clip("evenodd");
    })
    .onRenderFramePost((context) => context.restore());
  view.d3Force("charge").strength(-9).distanceMax(160);
  view.d3Force("link").distance(({ target }) => (target.kind === "job" ? 16 : target.reach))
    .strength(({ target }) => (target.kind === "job" ? 0.2 : 0.02));

  measure();
  window.addEventListener("resize", () => {
    measure();
    closeDetails();
  });
  const follow = (event) => {
    mouse = {
      x: event.clientX - window.innerWidth / 2,
      y: event.clientY - window.innerHeight / 2,
    };
  };
  element.addEventListener("pointermove", follow);
  element.addEventListener("pointerleave", () => {
    mouse = null;
  });
  element.addEventListener("click", (event) => {
    follow(event);
    const dot = dotUnderMouse();
    if (dot) {
      openDetails(dot);
    } else {
      closeDetails();
    }
  });
  document.getElementById("dot-close").addEventListener("click", closeDetails);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeDetails();
    }
  });

  return {
    /** Turn the graph on or off. While off, it does no work at all. */
    show,
    use,
    /** Show the latest data from a source. The graph must never stop a panel. */
    update(source, data) {
      try {
        update(source, data);
      } catch (error) {
        console.error("graph", source, error);
      }
    },
  };
}

// Whatever goes wrong here, the rest of the dashboard carries on without it.
const graph = (() => {
  try {
    return createGraph();
  } catch (error) {
    console.error("There is no graph:", error);
    document.getElementById("graph-toggle").hidden = true;
    return { show() {}, use() {}, update() {} };
  }
})();
