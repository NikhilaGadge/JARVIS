/* The ring: thin glowing waves laid around a circle, moved by real sound.

   Low sounds make big slow waves, high sounds small fast ripples. Thin dials turn
   slowly inside the waves, and a scale floats on either side. There are no blur
   filters, and it draws less often while quiet, to go easy on the GPU. */

const ring = (() => {
  const canvas = document.getElementById("ring");
  const context = canvas.getContext("2d");
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  const POINTS = 300; // around the circle, enough for the finest ripples
  const RESTING = 0.4; // radius, as a share of the canvas; matches --ring
  const QUIET_FRAME = 1000 / 30; // milliseconds
  const SOUND_LOST = 400; // milliseconds without a reading before making it up
  const RISE = 0.07; // seconds to follow a louder sound
  const FALL = 0.28; // and to settle again

  // Whole numbers of waves, so that each line meets itself. No two are alike.
  const lines = Array.from({ length: 7 }, (_, i) => ({
    low: 3 + (i % 3),
    mid: 8 + ((i * 3) % 7),
    high: 24 + ((i * 5) % 13),
    turn: i % 2 ? 1 : -1,
    size: 0.55 + 0.45 * Math.sin(i * 2.1 + 1) ** 2,
    offset: i * 0.9,
    colour: ["#5fd4ff", "#2f9fe8", "#9be8ff"][i % 3],
  }));

  /* The dials are drawn once and then only turned, which costs very little. Sizes
     are shares of the canvas. They stay between the words and the loudest waves. */
  const TURN = 2 * Math.PI;
  const INNER = [[-0.33, -0.33, 0.66, 0.66]]; // left, top, width, height
  const dials = [
    { // fine tick marks, with a longer one every tenth
      speed: 1,
      paint(stroke) {
        for (let i = 0; i < 120; i++) {
          const long = i % 10 === 0;
          stroke(0.322 - (long ? 0.014 : 0.007), 0.322, i / 120, long ? 0.8 : 0.35);
        }
      },
    },
    { // a broken band and two long arcs
      speed: -1.7,
      paint(stroke, arc) {
        for (let i = 0; i < 24; i++) {
          if (i % 6 !== 5) {
            arc(0.296, i / 24, (i + 0.6) / 24, i % 6 ? 0.22 : 0.6, 4);
          }
        }
        arc(0.284, 0.02, 0.21, 0.7, 1.3);
        arc(0.284, 0.55, 0.68, 0.7, 1.3);
      },
    },
    { // a ring of dots
      speed: 0.6,
      paint(stroke) {
        for (let i = 0; i < 90; i++) {
          stroke(0.27, 0.2722, i / 90, 0.4);
        }
      },
    },
  ];
  // Kept to the sides, where it clears the panels and the conversation.
  const scale = {
    areas: [[-0.48, -0.32, 0.14, 0.64], [0.34, -0.32, 0.14, 0.64]],
    paint(stroke, arc) {
      for (const side of [0, 0.5]) {
        arc(0.47, side - 0.1, side + 0.1, 0.4, 1);
        arc(0.476, side - 0.03, side + 0.03, 0.9, 2);
        for (let i = -10; i <= 10; i++) {
          stroke(0.47 - (i % 5 ? 0.007 : 0.014), 0.47, side + i / 100, i % 5 ? 0.35 : 0.8);
        }
      }
    },
  };
  // Specks of light drifting around the ring.
  const specks = Array.from({ length: 16 }, (_, i) => ({
    angle: i * 2.4,
    radius: 0.35 + 0.075 * Math.sin(i * 1.7),
    speed: (i % 2 ? 1 : -1) * (0.4 + (i % 5) / 5),
    size: 1 + (i % 3) * 0.6,
  }));

  const target = { low: 0, mid: 0, high: 0 };
  const sound = { low: 0, mid: 0, high: 0 };
  // Each kind of movement keeps its own clock, so a change of speed never jumps.
  const clock = { low: 0, mid: 0, high: 0, swirl: 0, dial: 0 };
  let swirl = 0; // 0 when still, 1 while thinking
  let state = "thinking";
  let heard = 0; // when the last reading came
  let last = performance.now();

  function resize() {
    const sharpness = Math.min(window.devicePixelRatio, 1.5);
    canvas.width = canvas.height = Math.round(canvas.clientWidth * sharpness);
    [...dials, scale].forEach(paint);
  }

  /** Draw a dial on a canvas of its own. Places around it go from 0 to 1. */
  function paint(dial) {
    const size = canvas.width;
    dial.image = document.createElement("canvas");
    dial.image.width = dial.image.height = size;
    const pen = dial.image.getContext("2d");
    pen.translate(size / 2, size / 2);
    pen.strokeStyle = "#5fd4ff";
    const line = (width, strength) => {
      pen.lineWidth = (width * size) / 600;
      pen.globalAlpha = strength;
      pen.stroke();
    };
    const stroke = (inner, outer, place, strength) => {
      const [x, y] = [Math.cos(place * TURN) * size, Math.sin(place * TURN) * size];
      pen.beginPath();
      pen.moveTo(inner * x, inner * y);
      pen.lineTo(outer * x, outer * y);
      line(1.2, strength);
    };
    const arc = (radius, from, to, strength, width) => {
      pen.beginPath();
      pen.arc(0, 0, radius * size, from * TURN, to * TURN);
      line(width, strength);
    };
    dial.paint(stroke, arc);
  }

  /** Copy only the areas of a dial that hold something, which spares the GPU. */
  function drawTurned({ image, areas = INNER }, angle) {
    const middle = canvas.width / 2;
    context.translate(middle, middle);
    context.rotate(angle);
    for (const area of areas) {
      const [x, y, width, height] = area.map((share) => Math.round(share * canvas.width));
      context.drawImage(image, x + middle, y + middle, width, height, x, y, width, height);
    }
    context.setTransform(1, 0, 0, 1, 0, 0);
  }

  function drawDials(pixel, loud) {
    context.globalAlpha = 0.6 + 0.4 * Math.max(loud, swirl);
    for (const dial of dials) {
      drawTurned(dial, clock.dial * dial.speed);
    }
    drawTurned(scale, 0.08 * Math.sin(clock.dial * 3));
    const middle = canvas.width / 2;
    context.fillStyle = "#9be8ff";
    specks.forEach((speck, i) => {
      const angle = speck.angle + clock.dial * speck.speed;
      const radius = canvas.width * (speck.radius + 0.008 * Math.sin(clock.dial * 5 + i));
      context.globalAlpha = 0.35 + 0.3 * Math.sin(clock.dial * 8 + i * 2);
      context.beginPath();
      context.arc(
        middle + radius * Math.cos(angle), middle + radius * Math.sin(angle),
        speck.size * pixel, 0, TURN,
      );
      context.fill();
    });
  }

  /** Move a value towards another at a pace that doesn't depend on frame rate. */
  function ease(from, to, seconds, passed) {
    return to + (from - to) * Math.exp(-passed / seconds);
  }

  function update(now, passed) {
    const talking = state === "listening" || state === "speaking";
    if (!talking) {
      target.low = target.mid = target.high = 0;
    } else if (now - heard > SOUND_LOST) {
      const beat = 0.5 + 0.5 * Math.sin(now / 180) * Math.sin(now / 470);
      Object.assign(target, { low: 0.6 * beat, mid: 0.4 * beat, high: 0.25 * beat });
    }
    for (const band in sound) {
      const seconds = target[band] > sound[band] ? RISE : FALL;
      sound[band] = ease(sound[band], target[band], seconds, passed);
    }
    swirl = ease(swirl, state === "thinking" ? 1 : 0, 0.5, passed);
    const pace = calm.matches ? passed / 5 : passed;
    clock.low += pace * (0.5 + 1.1 * sound.low);
    clock.mid += pace * (0.6 + 2.2 * sound.mid);
    clock.high += pace * (0.8 + 5 * sound.high);
    clock.swirl += pace * 0.9;
    clock.dial += pace * (0.07 + 0.3 * swirl); // the dials hurry while he thinks
  }

  function trace(line, index) {
    const middle = canvas.width / 2;
    const low = (0.007 + 0.036 * sound.low) * line.size;
    const mid = (0.003 + 0.022 * sound.mid) * line.size;
    const high = 0.017 * sound.high * line.size;
    const twist = 0.022 * swirl;
    const lowPhase = line.turn * clock.low + line.offset;
    const midPhase = -line.turn * clock.mid + line.offset * 2;
    const highPhase = line.turn * clock.high * 2 + line.offset * 3;
    const swirlPhase = index * 0.45 - clock.swirl * 2;
    context.beginPath();
    for (let i = 0; i < POINTS; i++) {
      const angle = (i / POINTS) * 2 * Math.PI;
      // Ripples gather in places, as they do along a real sound wave.
      const gather = 0.5 + 0.5 * Math.sin(2 * angle + midPhase * 0.5);
      const radius = canvas.width * (
        RESTING +
        low * Math.sin(line.low * angle + lowPhase) +
        mid * Math.sin(line.mid * angle + midPhase) * (0.4 + 0.6 * gather) +
        high * Math.sin(line.high * angle + highPhase) * gather +
        twist * Math.sin(2 * angle + swirlPhase)
      );
      context.lineTo(middle + radius * Math.cos(angle), middle + radius * Math.sin(angle));
    }
    context.closePath();
  }

  function draw() {
    const pixel = canvas.width / 600;
    const loud = Math.max(sound.low, sound.mid, sound.high);
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.globalCompositeOperation = "lighter"; // crossings shine
    drawDials(pixel, loud);
    lines.forEach((line, index) => {
      trace(line, index);
      context.strokeStyle = line.colour;
      // A wide faint stroke under a thin bright one looks like a glow.
      context.globalAlpha = 0.07 + 0.07 * loud;
      context.lineWidth = 9 * pixel;
      context.stroke();
      context.globalAlpha = 0.55 + 0.35 * loud;
      context.lineWidth = 1.3 * pixel;
      context.stroke();
    });
  }

  function frame(now) {
    requestAnimationFrame(frame);
    const quiet = Math.max(sound.low, sound.mid, sound.high) < 0.01;
    const talking = state === "listening" || state === "speaking";
    if (quiet && !talking && now - last < QUIET_FRAME - 4) {
      return;
    }
    // After a pause, such as being minimised, carry on instead of leaping ahead.
    update(now, Math.min((now - last) / 1000, 0.1));
    last = now;
    draw();
  }

  new ResizeObserver(resize).observe(canvas);
  requestAnimationFrame(frame);

  return {
    setState(next) {
      if (next !== state) {
        heard = performance.now();
      }
      state = next;
    },
    /** Take the latest strength of each band, from 0 to 1. */
    hear(bands) {
      if (state === "listening" || state === "speaking") {
        heard = performance.now();
        Object.assign(target, bands);
      }
    },
  };
})();
