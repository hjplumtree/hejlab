const el = (id) => document.getElementById(id);
let state;
let editing = null;
let draftBluetoothCommand;
let infoRequest = 0;
let infoDevice = null;
const checks = new Map();
let availableModels = [];
const time = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
const labels = {
  ready: "Reachable",
  authentication: "Authentication required",
  host_key: "Host key needs review",
  unreachable: "Unreachable",
  setup: "Setup required",
  checking: "Checking…",
  unchecked: "Not checked",
};

async function api(route, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Manager-Token": state.token},
    body: JSON.stringify(data),
  };
  const response = await fetch(route, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The operation failed.");
  return result;
}

function feedback(id, text = "", error = false) {
  const output = el(id);
  output.textContent = text;
  output.classList.toggle("error", error);
  if (id === "app-error") output.hidden = !text;
}

async function busy(control, label, target, operation) {
  const original = control.textContent;
  control.disabled = true;
  control.textContent = label;
  feedback(target);
  try {
    await operation();
  } catch (error) {
    feedback(target, error.message, true);
  } finally {
    control.disabled = false;
    control.textContent = original;
  }
}

function address(item) {
  return `${item.user}@${item.host}${item.port === 22 ? "" : `:${item.port}`}`;
}

function renderConnections() {
  const list = el("connection-list");
  const selected = el("summary-device").value;
  const focused = document.activeElement;
  const focusedRow = list.contains(focused) ? focused.closest("tr") : null;
  let replacement;
  const rows = state.connections.map((item) => {
    const row = el("connection-row").content.firstElementChild.cloneNode(true);
    row.dataset.connection = item.id;
    if (focusedRow?.dataset.connection === item.id) {
      replacement = [...row.querySelectorAll("[data-connection-action]")]
        .find((control) => control.dataset.connectionAction === focused.dataset.connectionAction);
    }
    const check = checks.get(item.id) || {state: "unchecked"};
    row.querySelector(".name").textContent = item.name;
    row.querySelector(".address").textContent = address(item);
    row.querySelector(".status").dataset.state = check.state;
    row.querySelector(".status-label").textContent = labels[check.state];
    if (check.checked_at) {
      const checkedAt = row.querySelector(".checked-at");
      checkedAt.dateTime = check.checked_at;
      checkedAt.textContent = time.format(new Date(check.checked_at));
    }
    const info = row.querySelector(".info");
    info.setAttribute("aria-label", `Device info for ${item.name}`);
    info.addEventListener("click", () => showDeviceInfo(item));
    const edit = row.querySelector(".edit");
    edit.setAttribute("aria-label", `Edit ${item.name}`);
    edit.addEventListener("click", () => showEditor(item));
    const connect = row.querySelector(".connect");
    connect.href = `ssh://${address(item)}`;
    connect.setAttribute("aria-label", `Connect to ${item.name}`);
    return row;
  });
  const checking = state.connections.some((item) => checks.get(item.id)?.state === "checking");
  list.replaceChildren(...rows);
  replacement?.focus({preventScroll: true});
  list.setAttribute("aria-busy", String(checking));
  el("empty").hidden = rows.length > 0;
  el("check-all").disabled = rows.length === 0 || checking;
  const reachable = state.connections.filter((item) => checks.get(item.id)?.state === "ready").length;
  const result = checking ? "Checking SSH…" : `${reachable} reachable`;
  el("overview").textContent = `${rows.length} ${rows.length === 1 ? "connection" : "connections"} · ${result}`;

  const options = state.connections.map((item) => new Option(item.name, item.id));
  el("summary-device").replaceChildren(...options);
  if (state.connections.some((item) => item.id === selected)) el("summary-device").value = selected;
  el("run-summary").disabled = options.length === 0 || availableModels.length === 0;
}

function renderAI() {
  const credential = state.openai.source;
  const tabKey = el("api-key").value.trim() && availableModels.length > 0;
  el("credential-status").textContent =
    tabKey ? "Using a key entered for this browser tab." :
    credential === "environment" ? "Using OPENAI_API_KEY from the local server environment." :
    credential === "keychain" ? "Using a key saved in macOS Keychain." : "No API key configured.";
  const choices = availableModels.length ? availableModels : [state.openai.model];
  el("model").replaceChildren(...choices.map((model) => new Option(model, model)));
  el("model").value = state.openai.model;
  el("model").disabled = availableModels.length === 0;
  el("remove-key").hidden = !state.openai.saved_key;
  el("report").hidden = !state.report;
  if (state.report) {
    el("report-label").textContent = `${state.report.name} · ${time.format(new Date(state.report.at))}`;
    el("report-text").textContent = state.report.text;
  }
}

async function reload() {
  state = await api("/api/state");
  renderConnections();
  renderAI();
}

async function checkConnections(ids) {
  for (const id of ids) checks.set(id, {state: "checking"});
  renderConnections();
  const todo = [...ids];
  await Promise.all(Array.from({length: Math.min(4, todo.length)}, async () => {
    while (todo.length > 0) {
      const id = todo.shift();
      try {
        checks.set(id, await api("/api/check", {id}));
      } catch {
        checks.set(id, {state: "unreachable"});
      }
    }
  }));
  renderConnections();
}

const byteFormat = new Intl.NumberFormat("en", {maximumFractionDigits: 1});
const byteUnits = [[1024 ** 4, "TiB"], [1024 ** 3, "GiB"], [1024 ** 2, "MiB"], [1024, "KiB"], [1, "B"]];

function formatBytes(bytes) {
  const [scale, name] = byteUnits.find(([scale]) => bytes >= scale) ?? [1, "B"];
  return `${byteFormat.format(bytes / scale)} ${name}`;
}

function formatUptime(seconds) {
  const minutes = Math.floor(seconds / 60);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor(minutes % 1440 / 60);
  return [days && `${days}d`, hours && `${hours}h`, minutes % 60 && `${minutes % 60}m`]
    .filter(Boolean).join(" ") || "Less than a minute";
}

function renderDeviceInfo(info) {
  const root = info.storage;
  const reserved = root ? root.total_bytes - root.used_bytes - root.available_bytes : 0;
  const memory = info.memory_total_bytes;
  const available = info.memory_available_bytes;
  const architecture = info.bits && info.architecture
    ? `${info.architecture} · ${info.bits}-bit OS` : info.architecture;
  const rows = [
    ["Hardware", info.model],
    ["Hostname", info.hostname],
    ["Operating system", info.os],
    ["Architecture", architecture],
    ["Uptime", info.uptime_seconds === null ? info.uptime_text : formatUptime(info.uptime_seconds)],
    ["Root filesystem", root && `${formatBytes(root.available_bytes)} free of ${formatBytes(root.total_bytes)} · ${formatBytes(root.used_bytes)} used`],
    ["Reserved space", reserved > 0 ? formatBytes(reserved) : null],
    ["Disk capacity", info.disk_bytes === null ? null : formatBytes(info.disk_bytes)],
    ["Memory", memory === null ? null : available === null ? formatBytes(memory)
      : `${formatBytes(available)} available of ${formatBytes(memory)}`],
  ];
  const facts = el("device-facts");
  facts.replaceChildren();
  for (const [name, value] of rows) {
    if (!value) continue;
    const term = document.createElement("dt");
    term.textContent = name;
    const detail = document.createElement("dd");
    detail.textContent = value;
    facts.append(term, detail);
  }
  facts.hidden = false;
  const checked = el("device-info-time");
  checked.textContent = `Read over SSH · ${time.format(new Date(info.checked_at))}`;
  checked.hidden = false;
}

async function showDeviceInfo(item) {
  const dialog = el("device-info");
  const request = ++infoRequest;
  infoDevice = item.id;
  el("device-info-name").textContent = item.name;
  el("device-facts").hidden = true;
  el("device-info-time").hidden = true;
  feedback("device-info-result", "Reading device information…");
  dialog.showModal();
  try {
    const info = await api("/api/device-info", {id: item.id});
    if (!dialog.open || request !== infoRequest) return;
    renderDeviceInfo(info);
    feedback("device-info-result");
  } catch (error) {
    if (dialog.open && request === infoRequest) feedback("device-info-result", error.message, true);
  }
}

el("close-info").addEventListener("click", () => el("device-info").close());
el("device-info").addEventListener("close", () => {
  if (el("device-info").open) return;
  const row = [...el("connection-list").rows].find((item) => item.dataset.connection === infoDevice);
  row?.querySelector(".info")?.focus({preventScroll: true});
});

function showEditor(item) {
  editing = item?.id || null;
  draftBluetoothCommand = null;
  const form = el("connection-form");
  form.reset();
  if (item) {
    for (const name of ["name", "host", "user", "port", "auth", "bluetooth", "backup_file"]) {
      form.elements.namedItem(name).value = item[name] ?? "";
    }
  }
  el("editor-title").textContent = item ? "Edit connection" : "Add connection";
  el("remove-connection").hidden = !item;
  el("copy-bluetooth").hidden = true;
  el("advanced").open = false;
  feedback("editor-result");
  el("backup-detail").textContent = item?.backup_at ?
    `Last backup: ${time.format(new Date(item.backup_at))}` : "";
  el("editor").showModal();
}

function draft() {
  const form = el("connection-form");
  if (!form.reportValidity()) return null;
  const data = Object.fromEntries(new FormData(form));
  data.port = Number(data.port);
  if (editing) data.id = editing;
  return data;
}

function checkMessage(result, prefix) {
  return result.detail || (result.state === "ready" ?
    `${prefix} reachable · ${result.elapsed_ms} ms` : labels[result.state]);
}

for (const tab of document.querySelectorAll(".tab")) {
  tab.addEventListener("click", () => {
    for (const view of document.querySelectorAll(".tab")) {
      const selected = view === tab;
      el(view.dataset.view).hidden = !selected;
      if (selected) view.setAttribute("aria-current", "page");
      else view.removeAttribute("aria-current");
    }
  });
}

el("add").addEventListener("click", () => {
  if (state) showEditor();
});
el("close-editor").addEventListener("click", () => el("editor").close());
el("check-all").addEventListener("click", () => busy(el("check-all"), "Checking…", "app-error", async () => {
  await checkConnections(state.connections.map(({id}) => id));
}));

el("test-draft").addEventListener("click", () => {
  const data = draft();
  if (!data) return;
  busy(el("test-draft"), "Testing…", "editor-result", async () => {
    const result = await api("/api/check-draft", data);
    feedback("editor-result", checkMessage(result, "SSH"), result.state !== "ready");
  });
});

el("test-bluetooth").addEventListener("click", () => {
  const data = draft();
  if (!data) return;
  draftBluetoothCommand = null;
  el("copy-bluetooth").hidden = true;
  busy(el("test-bluetooth"), "Checking…", "editor-result", async () => {
    const result = await api("/api/check-draft", {...data, transport: "bluetooth"});
    feedback("editor-result", checkMessage(result, "Bluetooth SSH"), result.state !== "ready");
    if (result.command) {
      draftBluetoothCommand = result.command;
      el("copy-bluetooth").hidden = false;
    }
  });
});

el("copy-bluetooth").addEventListener("click", async () => {
  if (!draftBluetoothCommand) return;
  try {
    await navigator.clipboard.writeText(draftBluetoothCommand);
    feedback("editor-result", "Bluetooth SSH command copied.");
  } catch {
    feedback("editor-result", "Clipboard access was blocked.", true);
  }
});

el("connection-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const data = draft();
  if (!data) return;
  busy(el("save-connection"), "Saving…", "editor-result", async () => {
    const result = await api("/api/save", data);
    checks.delete(result.id);
    await reload();
    el("editor").close();
    await checkConnections([result.id]);
  });
});

el("remove-connection").addEventListener("click", () => {
  if (!editing || !window.confirm("Remove this saved connection?")) return;
  busy(el("remove-connection"), "Removing…", "editor-result", async () => {
    await api("/api/remove", {id: editing});
    checks.delete(editing);
    await reload();
    el("editor").close();
  });
});

el("api-key").addEventListener("input", () => {
  if (!state) return;
  availableModels = [];
  renderAI();
  el("run-summary").disabled = true;
  feedback("api-result");
});

el("api-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!state) return;
  const input = el("api-key");
  const checkbox = el("remember-key");
  const key = input.value.trim();
  busy(el("connect-api"), "Connecting…", "api-result", async () => {
    input.disabled = true;
    checkbox.disabled = true;
    try {
      const {models} = await api("/api/openai/models", {key});
      const selected = models.includes(state.openai.model) ? state.openai.model : models[0];
      const remember = key && checkbox.checked;
      if (remember || selected !== state.openai.model) {
        await api("/api/openai/save", {model: selected, key: remember ? key : ""});
      }
      if (remember) {
        input.value = "";
        checkbox.checked = false;
      }
      availableModels = models;
      await reload();
      feedback("api-result", `Connected. ${models.length} ${models.length === 1 ? "model" : "models"} available for summaries.`);
    } finally {
      input.disabled = false;
      checkbox.disabled = false;
    }
  });
});

el("model").addEventListener("change", async () => {
  const field = el("model");
  field.disabled = true;
  el("run-summary").disabled = true;
  try {
    await api("/api/openai/save", {model: field.value});
    await reload();
    feedback("api-result", "Model saved.");
  } catch (error) {
    field.value = state.openai.model;
    feedback("api-result", error.message, true);
  } finally {
    field.disabled = availableModels.length === 0;
    el("run-summary").disabled = availableModels.length === 0 || state.connections.length === 0;
  }
});

el("remove-key").addEventListener("click", () => {
  if (!window.confirm("Remove the API key saved in Keychain?")) return;
  busy(el("remove-key"), "Removing…", "api-result", async () => {
    await api("/api/openai/save", {model: state.openai.model, remove: true});
    availableModels = [];
    await reload();
    feedback("api-result", "Saved key removed.");
  });
});

el("summary-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(el("run-summary"), "Running…", "summary-result", async () => {
    state.report = await api("/api/summary", {id: el("summary-device").value, key: el("api-key").value.trim()});
    renderAI();
    feedback("summary-result", "Summary saved locally.");
  });
});

async function start() {
  try {
    await reload();
    await checkConnections(state.connections.map(({id}) => id));
  } catch (error) {
    el("connection-list").setAttribute("aria-busy", "false");
    feedback("app-error", error.message, true);
  }
}
start();
