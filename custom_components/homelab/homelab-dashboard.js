// Dashboard strategy: builds an overview of all machines and one page per
// machine from what Home Assistant knows about the devices. New machines and
// services appear by themselves after a reload of the page.

const TEXT = {
  en: { overview: "Overview", services: "Services", history: "Last 24 hours", load: "Load", temperature: "Temperature", latency: "Response time", empty: "No machine yet. Add one under Settings → Devices & services → Homelab." },
  de: { overview: "Übersicht", services: "Dienste", history: "Letzte 24 Stunden", load: "Auslastung", temperature: "Temperatur", latency: "Antwortzeit", empty: "Noch kein Rechner. Hinzufügen unter Einstellungen → Geräte & Dienste → Homelab." },
};

export function text(hass) {
  return TEXT[(hass.locale?.language || hass.language || "en").split("-")[0]] || TEXT.en;
}

const nameOf = (device) => device.name_by_user || device.name || "?";
const byName = (a, b) => a.name.localeCompare(b.name);

// [{ id, name, entities: {key: [ids]}, services: [{name, up, latency}] }]
export function machines(hass) {
  const devices = Object.values(hass.devices || {}).filter((device) =>
    (device.identifiers || []).some(([domain]) => domain === "homelab"),
  );
  const entities = {};
  for (const entity of Object.values(hass.entities || {})) {
    if (entity.platform !== "homelab" || entity.hidden) continue;
    const own = (entities[entity.device_id] ??= {});
    (own[entity.translation_key] ??= []).push(entity.entity_id);
  }
  const ids = new Set(devices.map((device) => device.id));
  return devices
    .filter((device) => !ids.has(device.via_device_id))
    .map((device) => ({
      id: device.id,
      name: nameOf(device),
      entities: entities[device.id] || {},
      services: devices
        .filter((service) => service.via_device_id === device.id)
        .map((service) => ({
          name: nameOf(service),
          up: entities[service.id]?.service?.[0],
          latency: entities[service.id]?.latency?.[0],
        }))
        .filter((service) => service.up)
        .sort(byName),
    }))
    .sort(byName);
}

const all = (machine, ...keys) => keys.flatMap((key) => machine.entities[key] || []);

const tile = (entity, extra) => ({ type: "tile", entity, ...extra });

const serviceTile = (service) => tile(service.up, { name: service.name, color: "green" });

// "CPU" instead of "my-pi CPU": the machine's name is already in the heading.
export function shortName(hass, machine, entity) {
  const name = hass.states?.[entity]?.attributes?.friendly_name;
  const prefix = `${machine.name} `;
  return name?.startsWith(prefix) ? { name: name.slice(prefix.length) } : {};
}

const gauge = (entity, yellow, red, extra) => ({
  type: "gauge", entity, ...extra, min: 0, max: 100, needle: true,
  severity: { green: 0, yellow, red }, grid_options: { columns: 6 },
});

const graph = (title, entities, hours = 24) =>
  entities.length
    ? [{ type: "history-graph", ...(title && { title }), hours_to_show: hours, entities, grid_options: { columns: "full" } }]
    : [];

function overviewSection(hass, machine) {
  return {
    type: "grid",
    cards: [
      {
        type: "heading", heading: machine.name, icon: "mdi:server",
        tap_action: { action: "navigate", navigation_path: machine.id },
        badges: all(machine, "reachable").map((entity) => ({ type: "entity", entity })),
      },
      ...all(machine, "cpu", "memory", "temperature", "disk", "gpu").map((entity) => tile(entity, shortName(hass, machine, entity))),
      ...machine.services.map(serviceTile),
      ...graph("", all(machine, "cpu", "memory", "gpu").map((entity) => ({ entity, ...shortName(hass, machine, entity) })), 3),
    ],
  };
}

function machineView(hass, machine, t) {
  const short = (entity) => shortName(hass, machine, entity);
  const sections = [
    {
      type: "grid",
      cards: [
        { type: "heading", heading: machine.name, icon: "mdi:server" },
        ...all(machine, "cpu", "gpu").map((entity) => gauge(entity, 70, 90, short(entity))),
        ...all(machine, "memory", "disk").map((entity) => gauge(entity, 75, 90, short(entity))),
        ...all(machine, "reachable", "temperature", "gpu_temperature", "gpu_power", "boot_time").map((entity) => tile(entity, short(entity))),
      ],
    },
  ];
  if (machine.services.length) {
    sections.push({
      type: "grid",
      cards: [
        { type: "heading", heading: t.services, icon: "mdi:apps" },
        ...machine.services.flatMap((service) => [
          serviceTile(service),
          ...(service.latency ? [tile(service.latency, { name: t.latency })] : []),
        ]),
      ],
    });
  }
  sections.push({
    type: "grid",
    cards: [
      { type: "heading", heading: t.history, icon: "mdi:chart-line" },
      ...graph(t.load, all(machine, "cpu", "memory", "gpu").map((entity) => ({ entity, ...short(entity) }))),
      ...graph(t.temperature, all(machine, "temperature", "gpu_temperature").map((entity) => ({ entity, ...short(entity) }))),
      ...graph(
        t.latency,
        machine.services.filter((s) => s.latency).map((s) => ({ entity: s.latency, name: s.name })),
      ),
    ],
  });
  return { title: machine.name, path: machine.id, type: "sections", max_columns: 3, sections };
}

export function build(hass) {
  const t = text(hass);
  const found = machines(hass);
  const overview = found.length
    ? { type: "sections", max_columns: 3, sections: found.map((machine) => overviewSection(hass, machine)) }
    : { cards: [{ type: "markdown", content: t.empty }] };
  return {
    title: "Homelab",
    views: [{ title: t.overview, path: "overview", ...overview }, ...found.map((machine) => machineView(hass, machine, t))],
  };
}

class HomelabDashboardStrategy extends HTMLElement {
  static async generate(_config, hass) {
    return build(hass);
  }
}

// The frontend replaces the registry of custom elements while it starts, and
// whatever was defined before is lost. So wait until its own element exists.
customElements.whenDefined("home-assistant").then(() => {
  const name = "ll-strategy-dashboard-homelab";
  if (!customElements.get(name)) customElements.define(name, HomelabDashboardStrategy);
});

// Offers it in the "new dashboard" dialog, where Home Assistant supports that.
window.customStrategies = window.customStrategies || [];
window.customStrategies.push({ type: "homelab", strategyType: "dashboard", name: "Homelab" });
