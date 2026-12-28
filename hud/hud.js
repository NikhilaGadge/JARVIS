const MINUTE = 60 * 1000;
const WEATHER_EVERY = 15 * MINUTE;
const RETRY_AFTER = MINUTE;

function show(id, text) {
  document.getElementById(id).textContent = text;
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

async function updateWeather() {
  let weather;
  try {
    weather = await pywebview.api.weather();
  } catch {
    weather = { error: "The weather could not be read." };
  }
  if (weather.error) {
    show("temperature", "--");
    show("conditions", weather.error);
    show("forecast", "");
  } else {
    const rain = weather.rain_chance_percent;
    show("temperature", `${weather.now.temperature_c}°C`);
    show("conditions", `${weather.now.conditions} · ${weather.city}`);
    show(
      "forecast",
      `High ${weather.high_c}° · Low ${weather.low_c}°` +
        (rain === null ? "" : ` · Rain ${rain}%`),
    );
  }
  setTimeout(updateWeather, weather.error ? RETRY_AFTER : WEATHER_EVERY);
}

tick();
window.addEventListener("pywebviewready", updateWeather);
