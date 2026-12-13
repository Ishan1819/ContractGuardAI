const state = {
  contracts: [],
  mode: "single_contract",
  page: "dashboard",
  assistantContractId: "",
  calendarId: "",
  priorAssistantAnswer: "",
  priorAssistantQuestion: "",
};

const headings = {
  dashboard: "Dashboard",
  contracts: "Contracts",
  assistant: "AI assistant",
  obligations: "Obligations",
  calendar: "Google Calendar",
  notifications: "Notifications",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }
  if (!response.ok) {
    const detail = payload.detail || payload.message || response.statusText;
    throw new Error(`Request failed (${response.status}): ${detail}`);
  }
  return payload;
}

function toolPayload(result) {
  const content = result?.content;
  if (content && Array.isArray(content.content)) {
    for (const item of content.content) {
      if (typeof item?.text === "string") {
        try {
          return JSON.parse(item.text);
        } catch {
          continue;
        }
      }
    }
  }
  return content && typeof content === "object" ? content : result || {};
}

function toast(message, type = "") {
  const element = document.createElement("div");
  element.className = `toast ${type}`.trim();
  element.textContent = message;
  document.getElementById("toast-region").append(element);
  window.setTimeout(() => element.remove(), 5000);
}

function setBusy(button, busy, label) {
  if (busy) {
    button.dataset.originalLabel = button.textContent;
    button.disabled = true;
    button.textContent = label;
  } else {
    button.disabled = false;
    button.textContent = button.dataset.originalLabel || label;
  }
}

function showPage(name) {
  state.page = name;
  document.querySelectorAll(".page-view").forEach((section) => {
    section.classList.toggle("active", section.id === `page-${name}`);
  });
  document.querySelectorAll(".nav-link").forEach((link) => {
    link.classList.toggle("active", link.dataset.page === name);
  });
  document.getElementById("page-heading").textContent = headings[name] || "ContractGuard";
  document.getElementById("sidebar").classList.remove("open");
  if (name === "dashboard") loadDashboard();
  if (name === "contracts") loadContracts();
  if (name === "obligations") loadObligations();
  if (name === "calendar") loadCalendarEvents();
  if (name === "notifications") loadNotifications();
  if (name === "assistant") loadAssistantContracts();
}

function contractLabel(contract) {
  return contract.contract_name || contract.contract_id || "Untitled contract";
}

function vendorLabel(contract) {
  return contract.extracted_data?.vendor_name
    || contract.client_or_vendor
    || contract.extracted_data?.client_name
    || "—";
}

function dateLabel(value) {
  if (!value) return "—";
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

async function loadDashboard() {
  try {
    const summary = await api("/dashboard/summary");
    document.getElementById("stat-contracts").textContent = summary.total_contracts ?? 0;
    document.getElementById("stat-active").textContent = summary.active_contracts ?? 0;
    document.getElementById("stat-renewals").textContent = summary.upcoming_renewal_count ?? 0;
    document.getElementById("stat-pending").textContent = summary.pending_obligation_count ?? 0;
    document.getElementById("stat-overdue").textContent = summary.overdue_obligation_count ?? 0;

    const renewals = summary.upcoming_renewals || [];
    document.getElementById("renewals-table").innerHTML = renewals.map((item) => `
      <tr>
        <td><strong>${escapeHtml(item.contract_name || item.contract_id)}</strong></td>
        <td>${escapeHtml(item.details?.vendor_name || item.details?.client_or_vendor || "—")}</td>
        <td>${escapeHtml(dateLabel(item.due_date))}</td>
      </tr>`).join("");
    document.getElementById("renewals-empty").classList.toggle("hidden", renewals.length > 0);

    const overdue = summary.overdue_obligations || [];
    document.getElementById("overdue-list").innerHTML = overdue.map((item) => `
      <div class="compact-item">
        <strong>${escapeHtml(item.obligation_data?.description || item.obligation_data?.obligation || "Obligation")}</strong>
        <span>${escapeHtml(item.contract_name || item.contract_id)} · Due ${escapeHtml(dateLabel(item.due_date))}</span>
      </div>`).join("");
    document.getElementById("overdue-empty").classList.toggle("hidden", overdue.length > 0);
  } catch (error) {
    toast(error.message, "error");
  }
}

async function loadContracts(search = "") {
  try {
    const query = search.trim();
    const result = await api(`/contracts${query ? `?search=${encodeURIComponent(query)}` : ""}`);
    state.contracts = result.contracts || [];
    renderContracts(state.contracts);
    renderAssistantContractOptions();
  } catch (error) {
    toast(error.message, "error");
    document.getElementById("contract-count").textContent = "Could not load contracts.";
  }
}

function renderContracts(contracts) {
  const body = document.getElementById("contracts-table");
  document.getElementById("contract-count").textContent = `${contracts.length} contract${contracts.length === 1 ? "" : "s"}`;
  body.innerHTML = contracts.map((contract) => `
    <tr>
      <td><strong>${escapeHtml(contractLabel(contract))}</strong><span class="cell-subtitle">${escapeHtml(contract.contract_id)}</span></td>
      <td>${escapeHtml(vendorLabel(contract))}</td>
      <td><span class="status-pill ${escapeHtml(contract.status)}">${escapeHtml(contract.status || "unknown")}</span></td>
      <td>${escapeHtml(dateLabel(contract.renewal_date || contract.extracted_data?.renewal_date))}</td>
      <td><div class="contract-actions">
        <button class="button button-secondary button-small" data-open-contract="${escapeHtml(contract.contract_id)}">Ask AI</button>
        <button class="text-button" data-reextract-contract="${escapeHtml(contract.contract_id)}">Re-extract</button>
        <button class="delete-icon-button" data-delete-contract="${escapeHtml(contract.contract_id)}" title="Delete contract and PDF" aria-label="Delete ${escapeHtml(contractLabel(contract))} and its PDF">×</button>
      </div></td>
    </tr>`).join("");
  document.getElementById("contracts-empty").classList.toggle("hidden", contracts.length > 0);
  body.querySelectorAll("[data-open-contract]").forEach((button) => {
    button.addEventListener("click", () => openAssistantFor(button.dataset.openContract));
  });
  body.querySelectorAll("[data-reextract-contract]").forEach((button) => {
    button.addEventListener("click", () => reextractContract(button.dataset.reextractContract, button));
  });
  body.querySelectorAll("[data-delete-contract]").forEach((button) => {
    button.addEventListener("click", () => deleteContract(button.dataset.deleteContract, button));
  });
}

async function deleteContract(contractId, button) {
  const contract = state.contracts.find((item) => item.contract_id === contractId);
  const name = contract ? contractLabel(contract) : "this contract";
  if (!window.confirm(
    `Permanently delete ${name}, its stored PDF, and its obligations? ` +
    "Linked calendar events and sent-email history will remain, but will no longer link to this contract."
  )) return;
  setBusy(button, true, "Deleting…");
  try {
    const result = await api(`/contracts/${encodeURIComponent(contractId)}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: true }),
    });
    if (state.assistantContractId === contractId) state.assistantContractId = "";
    if (result.warnings?.length) {
      toast(`Contract deleted. ${result.warnings.join(" ")}`, "error");
    } else {
      toast("Contract and PDF deleted.", "success");
    }
    await Promise.all([loadContracts(), loadDashboard(), loadObligations()]);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    setBusy(button, false, "×");
  }
}

async function reextractContract(contractId, button) {
  setBusy(button, true, "Extracting…");
  try {
    await api(`/contracts/${encodeURIComponent(contractId)}/reextract`, { method: "POST" });
    toast("Contract details and obligations were refreshed.", "success");
    await Promise.all([loadContracts(), loadObligations(), loadDashboard()]);
  } catch (error) {
    toast(error.message, "error");
  } finally {
    setBusy(button, false, "Re-extract");
  }
}

function renderAssistantContractOptions() {
  const select = document.getElementById("assistant-contract");
  const filter = document.getElementById("assistant-contract-search").value.toLowerCase();
  const previous = state.assistantContractId || select.value;
  const contracts = state.contracts.filter((contract) => (
    `${contractLabel(contract)} ${vendorLabel(contract)}`.toLowerCase().includes(filter)
  ));
  select.innerHTML = `<option value="">Choose a contract…</option>${contracts.map((contract) => `
    <option value="${escapeHtml(contract.contract_id)}">${escapeHtml(contractLabel(contract))} — ${escapeHtml(vendorLabel(contract))}</option>
  `).join("")}`;
  if (contracts.some((contract) => contract.contract_id === previous)) select.value = previous;
  updateSelectedContract();
}

function updateSelectedContract() {
  const picker = document.getElementById("contract-picker");
  const banner = document.getElementById("selected-contract-banner");
  const note = document.getElementById("scope-note");
  const single = state.mode === "single_contract";
  picker.classList.toggle("hidden", !single);
  if (single) {
    const contract = state.contracts.find((item) => item.contract_id === document.getElementById("assistant-contract").value);
    if (contract) {
      state.assistantContractId = contract.contract_id;
      banner.textContent = `${contractLabel(contract)} · ${vendorLabel(contract)} · ID ${contract.contract_id}`;
      banner.classList.remove("hidden");
    } else {
      state.assistantContractId = "";
      banner.classList.add("hidden");
    }
    note.textContent = "Answers are scoped to this contract only. Other contracts are not included.";
  } else {
    state.assistantContractId = "";
    banner.classList.add("hidden");
    note.textContent = "Search covers the saved contract collection. Results identify their source contract and page where available.";
  }
}

async function loadAssistantContracts() {
  if (!state.contracts.length) await loadContracts();
  renderAssistantContractOptions();
}

function openAssistantFor(contractId) {
  state.mode = "single_contract";
  document.querySelectorAll(".mode-button").forEach((button) => {
    button.classList.toggle("active", button.dataset.mode === state.mode);
  });
  state.assistantContractId = contractId;
  showPage("assistant");
  renderAssistantContractOptions();
  document.getElementById("assistant-contract").value = contractId;
  updateSelectedContract();
  document.getElementById("chat-input").focus();
}

async function loadObligations() {
  try {
    const result = await api("/obligations?limit=5000");
    const payload = toolPayload(result);
    const items = payload.obligations || [];
    document.getElementById("obligations-table").innerHTML = items.map((item) => `
      <tr>
        <td><strong>${escapeHtml(item.obligation_data?.description || item.obligation_data?.obligation || "—")}</strong>
          ${item.obligation_data?.source_page ? `<span class="cell-subtitle">Source page ${escapeHtml(item.obligation_data.source_page)}</span>` : ""}
        </td>
        <td>${escapeHtml(item.contract_name || item.contract_id || "—")}</td>
        <td>${escapeHtml(item.obligation_data?.responsible_party || item.assigned_employee_id || "—")}</td>
        <td>${escapeHtml(dateLabel(item.due_date))}</td>
        <td><span class="status-pill ${escapeHtml(item.status)}">${escapeHtml(item.status || "pending")}</span></td>
      </tr>`).join("");
    document.getElementById("obligations-empty").classList.toggle("hidden", items.length > 0);
  } catch (error) {
    toast(error.message, "error");
  }
}

function calendarDateLabel(event) {
  const value = event.start?.dateTime || event.start?.date;
  if (!value) return "Date unavailable";
  if (event.start?.date) return dateLabel(value);
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

async function loadCalendarEvents() {
  const calendarId = document.getElementById("calendar-id").value.trim();
  state.calendarId = calendarId;
  const query = new URLSearchParams({ max_results: "100" });
  if (calendarId) query.set("calendar_id", calendarId);
  try {
    const result = await api(`/calendar/events?${query.toString()}`);
    const events = result.events || [];
    document.getElementById("calendar-timezone").textContent =
      `Showing the next 60 days · ${result.time_zone || "configured time zone"}`;
    document.getElementById("calendar-events").innerHTML = events.map((item) => `
      <tr>
        <td>${escapeHtml(calendarDateLabel(item))}</td>
        <td><strong>${escapeHtml(item.title || "Untitled event")}</strong></td>
        <td><span class="status-pill">${escapeHtml(item.event_type || "general")}</span></td>
        <td>${escapeHtml(item.contract_id || "—")}</td>
        <td><button class="text-button" data-calendar-detail="${escapeHtml(item.event_id || "")}">View details</button></td>
      </tr>`).join("");
    document.getElementById("calendar-empty").classList.toggle("hidden", events.length > 0);
    document.querySelectorAll("[data-calendar-detail]").forEach((button) => {
      button.addEventListener("click", () => loadCalendarEventDetails(button.dataset.calendarDetail));
    });
  } catch (error) {
    toast(error.message, "error");
  }
}

async function loadCalendarEventDetails(eventId) {
  if (!eventId) return;
  const query = new URLSearchParams();
  if (state.calendarId) query.set("calendar_id", state.calendarId);
  const queryString = query.toString();
  const suffix = queryString ? `?${queryString}` : "";
  try {
    const event = await api(`/calendar/events/${encodeURIComponent(eventId)}${suffix}`);
    const attendees = event.attendees?.length ? ` · Attendees: ${event.attendees.join(", ")}` : "";
    document.getElementById("calendar-detail").textContent =
      `${event.title || "Event"} · ${calendarDateLabel(event)} · Contract: ${event.contract_id || "none"}${attendees}`;
  } catch (error) {
    toast(error.message, "error");
  }
}

async function loadNotifications() {
  try {
    const [pendingResult, historyResult, summary] = await Promise.all([
      api("/notifications/pending"),
      api("/notifications/history?limit=100"),
      api("/dashboard/summary"),
    ]);
    const pending = toolPayload(pendingResult).notifications || [];
    const history = toolPayload(historyResult).notifications || [];
    const renewals = summary.upcoming_renewals || [];

    document.getElementById("notification-renewals").innerHTML = renewals.map((item) => `
      <tr><td>${escapeHtml(item.contract_name || item.contract_id)}</td><td>${escapeHtml(dateLabel(item.due_date))}</td><td>Renewal</td></tr>
    `).join("");
    document.getElementById("notification-renewals-empty").classList.toggle("hidden", renewals.length > 0);

    document.getElementById("pending-notifications").innerHTML = pending.map((item) => {
      const data = item.notification_data || {};
      return `<article class="notification-card">
        <div class="notification-card-head"><h4>${escapeHtml(data.subject || "Contract reminder")}</h4><span class="status-pill pending">Pending</span></div>
        <p>${escapeHtml(data.body || "No message content.")}</p>
        <div class="notification-meta">To: ${escapeHtml(data.recipient || "No recipient configured")} · Contract: ${escapeHtml(item.contract_id || "General")}</div>
        <div class="notification-actions">
          <button class="button button-primary button-small" data-send-notification="${escapeHtml(item.notification_id)}">Review and send</button>
          <button class="button button-secondary button-small" data-delete-notification="${escapeHtml(item.notification_id)}" data-notification-status="pending">Delete reminder</button>
        </div>
      </article>`;
    }).join("");
    document.getElementById("pending-empty").classList.toggle("hidden", pending.length > 0);
    document.querySelectorAll("[data-send-notification]").forEach((button) => {
      button.addEventListener("click", () => sendNotification(button.dataset.sendNotification, button));
    });

    document.getElementById("sent-notifications").innerHTML = history
      .filter((item) => item.status === "sent")
      .map((item) => {
        const data = item.notification_data || {};
        const channel = data.delivery_channel || "unknown";
        const channelLabel = channel === "smtp" ? "Email delivered" : channel === "console" ? "Console preview" : "Unknown";
        return `<tr>
          <td>${escapeHtml(data.recipient || "—")}</td>
          <td>${escapeHtml(data.subject || "Contract reminder")}</td>
          <td>${escapeHtml(item.sent_at || "—")}</td>
          <td><span class="delivery-label ${escapeHtml(channel)}">${escapeHtml(channelLabel)}</span></td>
          <td><button class="button button-secondary button-small" data-delete-notification="${escapeHtml(item.notification_id)}" data-notification-status="sent">Delete</button></td>
        </tr>`;
      }).join("");
    document.getElementById("sent-empty").classList.toggle("hidden", !history.some((item) => item.status === "sent"));
    document.querySelectorAll("[data-delete-notification]").forEach((button) => {
      button.addEventListener("click", () => deleteNotification(
        button.dataset.deleteNotification,
        button.dataset.notificationStatus,
        button,
      ));
    });
  } catch (error) {
    toast(error.message, "error");
  }
}

async function deleteNotification(notificationId, status, button) {
  const sent = status === "sent";
  const message = sent
    ? "Remove this sent reminder from history? This cannot recall an email that was already sent."
    : "Delete this pending reminder? It will not be sent.";
  if (!window.confirm(message)) return;
  setBusy(button, true, "Deleting…");
  try {
    await api(`/notifications/${encodeURIComponent(notificationId)}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: true }),
    });
    toast(sent ? "Reminder hidden from history; the email cannot be recalled." : "Pending reminder deleted.", "success");
    await loadNotifications();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    setBusy(button, false, sent ? "Delete" : "Delete reminder");
  }
}

async function sendNotification(notificationId, button) {
  if (!window.confirm("Send this reviewed reminder using the configured delivery channel?")) return;
  setBusy(button, true, "Sending…");
  try {
    const response = await api(`/notifications/${encodeURIComponent(notificationId)}/send`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: true }),
    });
    const notification = toolPayload(response).notification || {};
    if (notification.notification_data?.delivery_channel === "console") {
      toast("Console preview recorded; no email was delivered.", "success");
    } else {
      toast("Email sent.", "success");
    }
    await loadNotifications();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    setBusy(button, false, "Review and send");
  }
}

function addChatMessage(role, text, sources = []) {
  const log = document.getElementById("chat-log");
  log.querySelector(".chat-welcome")?.remove();
  const message = document.createElement("div");
  message.className = `chat-message ${role}`;
  const label = document.createElement("span");
  label.className = "chat-message-label";
  label.textContent = role === "user" ? "You" : "ContractGuard";
  const body = document.createElement("div");
  body.textContent = text;
  message.append(label, body);
  if (sources.length) {
    const sourceList = document.createElement("div");
    sourceList.className = "source-list";
    sources.slice(0, 12).forEach((source) => {
      const item = document.createElement("div");
      item.className = "source-item";
      const location = source.page ? ` · page ${source.page}` : "";
      item.textContent = `${source.contract_name || "Contract"} (${source.contract_id || "ID unavailable"})${location}: ${source.text || ""}`;
      sourceList.append(item);
    });
    message.append(sourceList);
  }
  log.append(message);
  log.scrollTop = log.scrollHeight;
  return message;
}

function isCalendarRequest(question) {
  const explicitDatedReminder = !/\b(email|e-mail|mail|inbox)\b/i.test(question)
    && /\b(?:create|add|set|schedule|put)\b.{0,100}\breminder\b.{0,40}\b(?:on|for)\s+\d{4}-\d{2}-\d{2}\b/i.test(question);
  return explicitDatedReminder
    || /\b(calendar|meeting|schedule|availability|event|invite|reschedule|appointment)\b/i.test(question)
    || /\b(deadline|renewal|payment|obligation)\s+reminder\b/i.test(question);
}

function calendarResultText(result) {
  const lines = [result.summary || result.error || "Calendar request completed."];
  if (result.existing_event) {
    lines.push(
      `Existing event: ${result.existing_event.title || "Untitled"} · ${calendarDateLabel(result.existing_event)}`
    );
  }
  if (Array.isArray(result.events) && result.events.length) {
    lines.push(...result.events.slice(0, 10).map((event) => (
      `${event.title || "Untitled"} · ${calendarDateLabel(event)} · Contract: ${event.contract_id || "none"}`
    )));
  }
  if (result.availability && !result.availability.available) {
    lines.push("The time is busy; no event was created.");
  }
  return lines.join("\n");
}

function addCalendarResult(result, originalRequest) {
  const message = addChatMessage("assistant", calendarResultText(result));
  if (!result.confirmation_required || !result.proposed_action) return;

  const action = result.proposed_action;
  const button = document.createElement("button");
  button.className = "button button-primary button-small calendar-action-button";
  button.textContent = action.action === "delete_calendar_event"
    ? "Approve deletion"
    : action.action === "update_calendar_event"
      ? "Approve update"
      : "Approve and schedule";
  button.addEventListener("click", () => approveCalendarAction(originalRequest, action, button));
  message.append(button);
}

async function approveCalendarAction(originalRequest, action, button) {
  if (action.action === "delete_calendar_event" && !window.confirm(
    "Permanently delete this Google Calendar event and notify attendees?"
  )) {
    button.disabled = true;
    button.textContent = "Canceled";
    return;
  }
  if (action.attendees?.length && !window.confirm(
    `Send Google Calendar invitations to: ${action.attendees.join(", ")}?`
  )) {
    button.disabled = true;
    button.textContent = "Canceled";
    return;
  }
  setBusy(button, true, "Applying…");
  let completed = false;
  try {
    const response = await api("/calendar/assistant", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        request: originalRequest,
        contract_id: state.mode === "single_contract"
          ? document.getElementById("assistant-contract").value || null
          : null,
        calendar_id: state.calendarId || null,
        calendar_action: action,
        approved: true,
      }),
    });
    const result = response.calendar_result || {};
    addCalendarResult(result, originalRequest);
    if (!result.error && !result.confirmation_required) {
      completed = true;
      button.disabled = true;
      button.textContent = "Completed";
      await loadCalendarEvents();
    }
  } catch (error) {
    addChatMessage("assistant", `The calendar change failed: ${error.message}`);
    toast(error.message, "error");
  } finally {
    if (!completed) setBusy(button, false, "Approve and schedule");
  }
}

async function askAssistant(event) {
  event.preventDefault();
  const input = document.getElementById("chat-input");
  const question = input.value.trim();
  if (!question) return;
  const contractId = document.getElementById("assistant-contract").value;
  if (state.mode === "single_contract" && !contractId) {
    toast("Select a contract before asking in Single Contract Mode.", "error");
    return;
  }

  addChatMessage("user", question);
  input.value = "";
  document.getElementById("chat-loading").classList.remove("hidden");
  document.getElementById("chat-send").disabled = true;
  const calendarRequest = isCalendarRequest(question);
  document.getElementById("chat-loading").textContent = calendarRequest
    ? "Checking calendar and contract details…"
    : "Searching contract evidence…";
  try {
    const response = await api(
      calendarRequest ? "/calendar/assistant" : "/contracts/assistant",
      {
      method: "POST",
      headers: { "Content-Type": "application/json" },
        body: JSON.stringify(calendarRequest ? {
          request: question,
          contract_id: state.mode === "single_contract" ? contractId : null,
          calendar_id: state.calendarId || null,
        } : {
          mode: state.mode,
          request: question,
          contract_id: state.mode === "single_contract" ? contractId : null,
          prior_assistant_answer: state.priorAssistantAnswer || null,
          prior_assistant_question: state.priorAssistantQuestion || null,
        }),
      }
    );
    if (calendarRequest) {
      const calendarResult = response.calendar_result || {};
      addCalendarResult(calendarResult, question);
      state.priorAssistantAnswer = calendarResultText(calendarResult);
      state.priorAssistantQuestion = question;
      if (state.page === "calendar") await loadCalendarEvents();
    } else {
      const answer = response.final_answer || "No answer was returned.";
      const intelligence = response.intelligence_result || {};
      addChatMessage("assistant", answer, intelligence.sources || []);
      if (response.notification_result && !response.notification_result.error) {
        await loadNotifications();
      } else if (response.intelligence_result || response.document_result) {
        state.priorAssistantAnswer = answer;
        state.priorAssistantQuestion = question;
      }
    }
  } catch (error) {
    addChatMessage("assistant", `I couldn't complete that request: ${error.message}`);
    toast(error.message, "error");
  } finally {
    document.getElementById("chat-loading").classList.add("hidden");
    document.getElementById("chat-send").disabled = false;
  }
}

async function uploadContract() {
  const fileInput = document.getElementById("contract-file");
  const button = document.getElementById("upload-button");
  const status = document.getElementById("upload-status");
  const file = fileInput.files?.[0];
  if (!file) {
    toast("Choose a PDF file first.", "error");
    return;
  }
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    toast("Only PDF uploads are supported.", "error");
    return;
  }
  const formData = new FormData();
  formData.append("file", file);
  setBusy(button, true, "Extracting…");
  status.textContent = "Uploading PDF and extracting contract details…";
  try {
    const result = await api("/contracts/upload", { method: "POST", body: formData });
    status.textContent = `Saved ${result.contract?.contract_name || file.name}.`;
    toast("Contract uploaded and extracted.", "success");
    fileInput.value = "";
    await Promise.all([loadContracts(), loadDashboard(), loadObligations()]);
  } catch (error) {
    status.textContent = "";
    toast(error.message, "error");
  } finally {
    setBusy(button, false, "Upload and extract");
  }
}

document.querySelectorAll(".nav-link").forEach((button) => {
  button.addEventListener("click", () => showPage(button.dataset.page));
});
document.querySelectorAll("[data-navigate]").forEach((button) => {
  button.addEventListener("click", () => showPage(button.dataset.navigate));
});
document.querySelectorAll(".mode-button").forEach((button) => {
  button.addEventListener("click", () => {
    state.mode = button.dataset.mode;
    document.querySelectorAll(".mode-button").forEach((item) => {
      item.classList.toggle("active", item === button);
    });
    updateSelectedContract();
  });
});
document.getElementById("assistant-contract").addEventListener("change", updateSelectedContract);
document.getElementById("assistant-contract-search").addEventListener("input", renderAssistantContractOptions);
document.getElementById("contract-search").addEventListener("input", (event) => {
  loadContracts(event.target.value);
});
document.getElementById("upload-button").addEventListener("click", uploadContract);
document.getElementById("chat-form").addEventListener("submit", askAssistant);
document.getElementById("refresh-dashboard").addEventListener("click", loadDashboard);
document.getElementById("refresh-obligations").addEventListener("click", loadObligations);
document.getElementById("refresh-notifications").addEventListener("click", loadNotifications);
document.getElementById("refresh-calendar").addEventListener("click", loadCalendarEvents);
document.getElementById("calendar-id").addEventListener("change", loadCalendarEvents);
document.getElementById("menu-toggle").addEventListener("click", () => {
  document.getElementById("sidebar").classList.toggle("open");
});

Promise.all([loadDashboard(), loadContracts(), loadObligations()]);
