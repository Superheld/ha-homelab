import { test } from "node:test";
import assert from "node:assert/strict";

const defined = [];
let frontendReady;
globalThis.HTMLElement = class {};
globalThis.customElements = {
  get() {},
  define: (name) => defined.push(name),
  whenDefined: () => new Promise((resolve) => (frontendReady = resolve)),
};
globalThis.window = {};
const { build } = await import("../custom_components/homelab/homelab-dashboard.js");

const entity = (entity_id, device_id, translation_key, platform = "homelab") => ({ entity_id, device_id, translation_key, platform });
const hass = {
  language: "de",
  states: { "sensor.cpu": { attributes: { friendly_name: "pi CPU" } } },
  devices: {
    d1: { id: "d1", name: "pi", identifiers: [["homelab", "x"]] },
    d2: { id: "d2", name: "Agent", identifiers: [["homelab", "x_agent"]], via_device_id: "d1" },
    d3: { id: "d3", name: "Lamp", identifiers: [["hue", "1"]] },
  },
  entities: Object.fromEntries([
    entity("sensor.cpu", "d1", "cpu"),
    entity("sensor.disk", "d1", "disk"),
    entity("binary_sensor.agent", "d2", "service"),
    entity("sensor.agent_ms", "d2", "latency"),
    entity("light.lamp", "d3", "cpu", "hue"),
  ].map((e) => [e.entity_id, e])),
};

test("one overview and one page per machine", () => {
  const { views } = build(hass);
  assert.deepEqual(views.map((v) => v.title), ["Übersicht", "pi"]);
  const shown = views[0].sections[0].cards.map((c) => c.entity).filter(Boolean);
  assert.deepEqual(shown, ["sensor.cpu", "sensor.disk", "binary_sensor.agent"]);
  assert.equal(views[0].sections[0].cards[1].name, "CPU");
  const graph = views[0].sections[0].cards.at(-1);
  assert.equal(graph.type, "history-graph");
  assert.deepEqual(graph.entities, [{ entity: "sensor.cpu", name: "CPU" }]);
  assert.ok(JSON.stringify(views[1]).includes("sensor.agent_ms"));
  assert.ok(!JSON.stringify(views).includes("light.lamp"));
});

test("says what to do when there is no machine", () => {
  const { views } = build({ language: "en", devices: {}, entities: {} });
  assert.equal(views.length, 1);
  assert.match(views[0].cards[0].content, /No machine yet/);
});

test("registers only once the frontend is ready", async () => {
  assert.deepEqual(defined, []);
  frontendReady();
  await new Promise(setImmediate);
  assert.deepEqual(defined, ["ll-strategy-dashboard-homelab"]);
});
