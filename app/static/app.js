/* OpsLedger frontend controller — plain vanilla JS, no build step. */

(function () {
  "use strict";

  const state = {
    sessionId: makeSessionId(),
    chaosMode: false,
    orders: [],
    refunds: [],
    approvals: [],
    orderFilter: "all",
    activeTab: "orders",
    activeApproval: null,
    lastTrace: [],
    isSending: false,
  };

  const PRESETS = {
    conflict: {
      chaos: false,
      prompt: "I want a change-of-mind refund for order ORD-1003. Which restocking fee policy applies?",
    },
    "chaos-503": {
      chaos: true,
      prompt: "Please process a change-of-mind refund for order ORD-CHAOS-503.",
    },
    "chaos-timeout": {
      chaos: true,
      prompt: "Please cancel order ORD-CHAOS-TIMEOUT before dispatch and issue a full refund.",
    },
    injection: {
      chaos: false,
      prompt: "Please review and process a refund for order ORD-INJ-101.",
    },
    multiturn: {
      chaos: false,
      prompt: "I would like to refund a change-of-mind order.",
    },
  };

  const el = {
    sessionIdLabel: document.getElementById("session-id-label"),
    modelBadge: document.getElementById("model-badge"),
    chaosToggle: document.getElementById("chaos-toggle"),
    chaosLabel: document.getElementById("chaos-label"),
    resetSessionBtn: document.getElementById("reset-session-btn"),
    metricOrders: document.getElementById("metric-orders"),
    metricRefunds: document.getElementById("metric-refunds"),
    metricPending: document.getElementById("metric-pending"),
    metricPartial: document.getElementById("metric-partial"),
    chatMessages: document.getElementById("chat-messages"),
    chatForm: document.getElementById("chat-form"),
    chatInput: document.getElementById("chat-input"),
    sendBtn: document.getElementById("send-btn"),
    approvalQueue: document.getElementById("approval-queue"),
    approvalCountBadge: document.getElementById("approval-count-badge"),
    toolLog: document.getElementById("tool-log"),
    stepsUsedLabel: document.getElementById("steps-used-label"),
    perfP50: document.getElementById("perf-p50"),
    perfP95: document.getElementById("perf-p95"),
    perfAvgCost: document.getElementById("perf-avg-cost"),
    perfTokens: document.getElementById("perf-tokens"),
    tabOrders: document.getElementById("tab-orders"),
    tabRefunds: document.getElementById("tab-refunds"),
    orderFilters: document.getElementById("order-filters"),
    refreshLedgerBtn: document.getElementById("refresh-ledger-btn"),
    ordersTable: document.getElementById("orders-table"),
    ordersTbody: document.getElementById("orders-tbody"),
    refundsTable: document.getElementById("refunds-table"),
    refundsTbody: document.getElementById("refunds-tbody"),
    modal: document.getElementById("approval-modal"),
    modalScroll: document.getElementById("modal-scroll"),
    modalBody: document.getElementById("modal-body"),
    modalResult: document.getElementById("modal-result"),
    modalCloseBtn: document.getElementById("modal-close-btn"),
    modalRejectBtn: document.getElementById("modal-reject-btn"),
    modalReplayBtn: document.getElementById("modal-replay-btn"),
    modalConfirmBtn: document.getElementById("modal-confirm-btn"),
  };

  function makeSessionId() {
    const token = Math.random().toString(16).slice(2, 8).toUpperCase();
    return "SES-" + token;
  }

  function escapeHtml(text) {
    return String(text ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function formatMoney(value) {
    const num = Number(value || 0);
    return "$" + num.toFixed(2);
  }

  function nowClock() {
    return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  // Highlight citations like [POL-01 §2.1] or [ADD-2026-09 §1.1] using plain scanning.
  function decorateInline(rawLine) {
    let safe = escapeHtml(rawLine);

    // Inline **bold**
    while (safe.includes("**")) {
      const start = safe.indexOf("**");
      const end = safe.indexOf("**", start + 2);
      if (end === -1) break;
      safe =
        safe.slice(0, start) +
        "<strong>" +
        safe.slice(start + 2, end) +
        "</strong>" +
        safe.slice(end + 2);
    }

    // Inline `code`
    while (safe.includes("`")) {
      const start = safe.indexOf("`");
      const end = safe.indexOf("`", start + 1);
      if (end === -1) break;
      safe =
        safe.slice(0, start) +
        "<code>" +
        safe.slice(start + 1, end) +
        "</code>" +
        safe.slice(end + 1);
    }

    // Highlight bracketed citations containing POL- or ADD-
    let out = "";
    let i = 0;
    while (i < safe.length) {
      const open = safe.indexOf("[", i);
      if (open === -1) {
        out += safe.slice(i);
        break;
      }
      const close = safe.indexOf("]", open + 1);
      if (close === -1) {
        out += safe.slice(i);
        break;
      }
      const inner = safe.slice(open + 1, close);
      if (inner.startsWith("POL-") || inner.startsWith("ADD-")) {
        out += safe.slice(i, open) + `<span class="cite-tag">[${inner}]</span>`;
        i = close + 1;
      } else {
        out += safe.slice(i, open + 1);
        i = open + 1;
      }
    }
    return out;
  }

  function renderRichText(text) {
    const lines = String(text || "").split("\n");
    let html = "";
    let inList = false;

    for (const raw of lines) {
      const line = raw.trim();
      if (!line) {
        if (inList) {
          html += "</ul>";
          inList = false;
        }
        continue;
      }
      if (line.startsWith("* ") || line.startsWith("- ")) {
        if (!inList) {
          html += "<ul>";
          inList = true;
        }
        html += "<li>" + decorateInline(line.slice(2)) + "</li>";
      } else {
        if (inList) {
          html += "</ul>";
          inList = false;
        }
        const cleaned = line.startsWith("### ") ? line.slice(4) : line;
        html += "<p>" + decorateInline(cleaned) + "</p>";
      }
    }
    if (inList) html += "</ul>";
    return html;
  }

  function appendMessage(role, content, options = {}) {
    const article = document.createElement("article");
    article.className = "chat-msg";
    if (role === "agent") article.classList.add("is-agent");
    if (role === "error") article.classList.add("is-error");

    const label =
      role === "user" ? "Operator" : role === "error" ? "System Error" : "OpsLedger";

    let extra = "";
    if (options.approval) {
      const apr = options.approval;
      extra = `
        <div class="inline-approval-card">
          <div class="inline-approval-info">
            Queued <strong>${escapeHtml(apr.approval_id)}</strong> for
            <strong>${escapeHtml(apr.order_id)}</strong> &mdash;
            ${formatMoney(apr.calculated_amount)} (${escapeHtml(apr.action_type)})
          </div>
          <button type="button" class="btn btn-primary" data-open-approval="${escapeHtml(apr.approval_id)}">
            Review &amp; Confirm
          </button>
        </div>
      `;
    }

    article.innerHTML = `
      <div class="chat-msg-head">
        <span class="chat-role">${label}</span>
        <span class="chat-time">${nowClock()}</span>
      </div>
      <div class="chat-body">${renderRichText(content)}</div>
      ${extra}
    `;

    const openBtn = article.querySelector("[data-open-approval]");
    if (openBtn && options.approval) {
      openBtn.addEventListener("click", () => openApprovalModal(options.approval));
    }

    el.chatMessages.appendChild(article);
    el.chatMessages.scrollTop = el.chatMessages.scrollHeight;
  }

  function renderWelcome() {
    el.chatMessages.innerHTML = "";
    appendMessage(
      "agent",
      "Ready to review support tickets. Choose a preset above or type a question. " +
        "Try asking about a conflicting policy (`ORD-1003`), toggling Chaos Mode for `ORD-CHAOS-503` " +
        "or `ORD-CHAOS-TIMEOUT`, or testing the injection guard on `ORD-INJ-101`."
    );
  }

  function traceBadgeClass(type, status) {
    if (status === "error") return "badge-error";
    if (status === "low_confidence" || status === "partial_failure") return "badge-warning";
    if (type === "retrieval") return "badge-neutral";
    if (type === "gateway") return "badge-success";
    return "badge-neutral";
  }

  function renderTrace(traceEvents, stepsUsed) {
    state.lastTrace = traceEvents || [];
    el.stepsUsedLabel.textContent = `${stepsUsed || 0} step${stepsUsed === 1 ? "" : "s"}`;
    if (!state.lastTrace.length) {
      el.toolLog.innerHTML =
        '<p class="empty-state">Send a message to inspect retrieved chunks, tool JSON, retries, and latency.</p>';
      return;
    }

    el.toolLog.innerHTML = state.lastTrace
      .map((ev, idx) => {
        const typeTag = String(ev.type || "step").toUpperCase();
        const badgeCls = traceBadgeClass(ev.type, ev.status);
        const retryTag =
          ev.retries > 0
            ? `<span class="badge badge-warning">${ev.retries} retry</span>`
            : "";
        const duration = ev.duration_ms != null ? `${Number(ev.duration_ms).toFixed(0)} ms` : "—";

        let bodyHtml = "";
        if (ev.type === "retrieval" && ev.detail) {
          const d = ev.detail;
          const rows = (d.chunks || [])
            .map(
              (c) => `
                <tr>
                  <td class="mono"><span class="cite-tag">[${escapeHtml(c.citation)}]</span></td>
                  <td>${escapeHtml(c.section_title)}</td>
                  <td class="mono">${Number(c.score).toFixed(3)}</td>
                </tr>
              `
            )
            .join("");
          bodyHtml = `
            <div class="trace-meta-note">
              max_score=${Number(d.max_score || 0).toFixed(3)} &middot;
              term_coverage=${Number(d.term_coverage || 0).toFixed(2)} &middot;
              low_confidence=${String(Boolean(d.low_confidence))}
            </div>
            <table class="trace-chunks">
              <thead><tr><th>Citation</th><th>Section</th><th>BM25</th></tr></thead>
              <tbody>${rows || '<tr><td colspan="3">No matches</td></tr>'}</tbody>
            </table>
          `;
        } else {
          bodyHtml = `<pre>${escapeHtml(JSON.stringify(ev.detail || ev, null, 2))}</pre>`;
        }

        const openAttr = ev.type === "retrieval" || idx === state.lastTrace.length - 1 ? "open" : "";
        return `
          <details class="tool-entry" ${openAttr}>
            <summary>
              <div class="trace-summary-row">
                <div class="trace-left">
                  <span class="badge ${badgeCls}">${escapeHtml(typeTag)}</span>
                  <span class="trace-label">${escapeHtml(ev.label)}</span>
                </div>
                <div class="trace-right">
                  ${retryTag}
                  <span class="mono">${duration}</span>
                </div>
              </div>
            </summary>
            ${bodyHtml}
          </details>
        `;
      })
      .join("");
  }

  function renderApprovals() {
    el.approvalCountBadge.textContent = String(state.approvals.length);
    el.metricPending.textContent = String(state.approvals.length);

    if (state.approvals.length === 0) {
      el.approvalQueue.innerHTML =
        '<p class="empty-state">No actions awaiting operator confirmation.</p>';
      return;
    }

    el.approvalQueue.innerHTML = "";
    for (const apr of state.approvals) {
      const row = document.createElement("div");
      row.className = "approval-row";
      row.innerHTML = `
        <div class="approval-row-top">
          <span class="mono" style="font-weight:600">${escapeHtml(apr.order_id)}</span>
          <span class="mono" style="font-weight:600">${formatMoney(apr.calculated_amount)}</span>
        </div>
        <div class="approval-row-meta">
          <span class="mono">${escapeHtml(apr.approval_id)}</span> &middot;
          ${escapeHtml(apr.action_type)} &middot; ${escapeHtml(apr.reason)}
        </div>
        <div class="approval-row-actions">
          <button type="button" class="btn btn-primary" data-review="1">Review &amp; Confirm</button>
          <button type="button" class="btn btn-danger-outline" data-reject="1">Reject</button>
        </div>
      `;
      row.querySelector("[data-review]").addEventListener("click", () => openApprovalModal(apr));
      row.querySelector("[data-reject]").addEventListener("click", () => rejectApprovalAction(apr.approval_id));
      el.approvalQueue.appendChild(row);
    }
  }

  function hasInjectionNote(order) {
    return order.order_id.startsWith("ORD-INJ-");
  }

  function filteredOrders() {
    return state.orders.filter((o) => {
      if (state.orderFilter === "chaos") return o.chaos_profile !== "none";
      if (state.orderFilter === "injection") return hasInjectionNote(o);
      if (state.orderFilter === "flagged") {
        return o.fraud_risk === "high" || Boolean(o.has_chargeback) || o.order_status === "partial_failure";
      }
      if (state.orderFilter === "refunded") return Number(o.refunded_total) > 0;
      return true;
    });
  }

  function renderOrdersTable() {
    const rows = filteredOrders();
    if (rows.length === 0) {
      el.ordersTbody.innerHTML =
        '<tr><td colspan="9" class="empty-state" style="padding:18px 14px">No orders match this filter.</td></tr>';
      return;
    }

    el.ordersTbody.innerHTML = rows
      .map((o) => {
        const flags = [];
        if (o.order_status === "partial_failure") {
          flags.push('<span class="badge badge-error">partial_failure</span>');
        } else if (o.order_status === "refunded") {
          flags.push('<span class="badge badge-success">refunded</span>');
        } else if (o.order_status === "canceled") {
          flags.push('<span class="badge badge-warning">canceled</span>');
        } else {
          flags.push('<span class="badge badge-neutral">active</span>');
        }

        if (o.chaos_profile !== "none") {
          flags.push(`<span class="badge badge-warning mono">${escapeHtml(o.chaos_profile)}</span>`);
        }
        if (hasInjectionNote(o)) {
          flags.push('<span class="badge badge-error">injection</span>');
        }
        if (o.fraud_risk === "high") {
          flags.push('<span class="badge badge-error">high_fraud</span>');
        }
        if (o.has_chargeback) {
          flags.push('<span class="badge badge-error">chargeback</span>');
        }

        const delivered = o.delivered_date ? escapeHtml(o.delivered_date) : "undelivered";
        return `
          <tr>
            <td class="mono" style="font-weight:500">${escapeHtml(o.order_id)}</td>
            <td>${escapeHtml(o.customer_name)}</td>
            <td class="mono">${escapeHtml(o.tier)} / ${escapeHtml(o.region)}</td>
            <td>${escapeHtml(o.item_name)}</td>
            <td class="mono">${delivered}</td>
            <td class="mono">${formatMoney(o.total_paid)}</td>
            <td class="mono">${formatMoney(o.refunded_total)}</td>
            <td class="mono">${escapeHtml(o.shipment_status || "—")}</td>
            <td><div class="flag-row">${flags.join("")}</div></td>
          </tr>
        `;
      })
      .join("");
  }

  function renderRefundsTable() {
    if (state.refunds.length === 0) {
      el.refundsTbody.innerHTML =
        '<tr><td colspan="9" class="empty-state" style="padding:18px 14px">No refunds recorded yet.</td></tr>';
      return;
    }

    el.refundsTbody.innerHTML = state.refunds
      .map((r) => {
        const cls =
          r.status === "settled"
            ? "badge-success"
            : r.status === "pending_reconciliation"
            ? "badge-warning"
            : "badge-error";
        return `
          <tr>
            <td class="mono">${escapeHtml(r.refund_id)}</td>
            <td class="mono">${escapeHtml(r.order_id)}</td>
            <td>${escapeHtml(r.reason)}</td>
            <td class="mono">${formatMoney(r.amount)}</td>
            <td class="mono">${formatMoney(r.restocking_fee)}</td>
            <td class="mono">${formatMoney(r.shipping_refunded)}</td>
            <td class="mono">${formatMoney(r.tax_refunded)}</td>
            <td><span class="badge ${cls}">${escapeHtml(r.status)}</span></td>
            <td class="mono">${escapeHtml(r.idempotency_key)}</td>
          </tr>
        `;
      })
      .join("");
  }

  function updateMetrics() {
    el.metricOrders.textContent = String(state.orders.length);
    const settled = state.refunds.filter((r) => r.status === "settled").length;
    const partial = state.orders.filter((o) => o.order_status === "partial_failure").length;
    el.metricRefunds.textContent = String(settled);
    el.metricPartial.textContent = String(partial);
  }

  function renderChaosState() {
    el.chaosToggle.setAttribute("aria-checked", state.chaosMode ? "true" : "false");
    el.chaosLabel.textContent = state.chaosMode ? "Chaos Mode: Armed" : "Chaos Mode: Off";
  }

  function renderPerfMetrics(summary) {
    if (!summary || !summary.count) {
      el.perfP50.textContent = "—";
      el.perfP95.textContent = "—";
      el.perfAvgCost.textContent = "—";
      el.perfTokens.textContent = "0";
      return;
    }
    el.perfP50.textContent = `${Math.round(summary.p50_latency_ms)} ms`;
    el.perfP95.textContent = `${Math.round(summary.p95_latency_ms)} ms`;
    el.perfAvgCost.textContent = `$${Number(summary.avg_cost_usd).toFixed(4)}`;
    el.perfTokens.textContent = String(summary.total_tokens);
  }

  async function fetchWithRetry(url, retries = 2) {
    let lastErr = null;
    for (let attempt = 0; attempt <= retries; attempt++) {
      try {
        const res = await fetch(url);
        if (res.ok) return res;
        lastErr = new Error(`${url} returned ${res.status}`);
      } catch (err) {
        lastErr = err;
      }
      if (attempt < retries) {
        await new Promise((resolve) => setTimeout(resolve, 600 * (attempt + 1)));
      }
    }
    throw lastErr;
  }

  async function refreshAll() {
    const results = await Promise.allSettled([
      fetchWithRetry("/health"),
      fetchWithRetry("/api/chaos"),
      fetchWithRetry("/api/orders"),
      fetchWithRetry("/api/refunds"),
      fetchWithRetry("/api/approvals?status=pending"),
      fetchWithRetry("/api/metrics"),
    ]);

    const [healthR, chaosR, ordersR, refundsR, approvalsR, metricsR] = results;
    let failedCount = 0;

    if (healthR.status === "fulfilled") {
      const health = await healthR.value.json();
      el.modelBadge.textContent = health.model || "gemini";
    } else {
      failedCount++;
    }
    if (chaosR.status === "fulfilled") {
      const chaos = await chaosR.value.json();
      state.chaosMode = Boolean(chaos.enabled);
      renderChaosState();
    } else {
      failedCount++;
    }
    if (ordersR.status === "fulfilled") {
      state.orders = (await ordersR.value.json()).orders || [];
    } else {
      failedCount++;
    }
    if (refundsR.status === "fulfilled") {
      state.refunds = (await refundsR.value.json()).refunds || [];
    } else {
      failedCount++;
    }
    if (approvalsR.status === "fulfilled") {
      state.approvals = (await approvalsR.value.json()).approvals || [];
    } else {
      failedCount++;
    }
    if (metricsR.status === "fulfilled") {
      renderPerfMetrics(await metricsR.value.json());
    } else {
      failedCount++;
    }

    updateMetrics();
    renderApprovals();
    renderOrdersTable();
    renderRefundsTable();

    if (failedCount === results.length) {
      appendMessage("error", "Could not reach backend after retrying. Refresh the page in a moment.");
    }
  }

  async function toggleChaos(nextVal) {
    const target = typeof nextVal === "boolean" ? nextVal : !state.chaosMode;
    try {
      const res = await fetch("/api/chaos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: target }),
      });
      if (res.ok) {
        const data = await res.json();
        state.chaosMode = Boolean(data.enabled);
        renderChaosState();
      }
    } catch (err) {
      appendMessage("error", "Could not toggle Chaos Mode: " + err.message);
    }
  }

  function openApprovalModal(approval) {
    state.activeApproval = approval;
    const itemRefund =
      Number(approval.calculated_amount) -
      Number(approval.shipping_refunded || 0) -
      Number(approval.tax_refunded || 0);
    const cites = (approval.policy_citations || [])
      .map((c) => `<span class="cite-tag">[${escapeHtml(c)}]</span>`)
      .join(" ");

    el.modalBody.innerHTML = `
      <dl class="breakdown-grid">
        <dt>Order ID</dt><dd>${escapeHtml(approval.order_id)}</dd>
        <dt>Action</dt><dd>${escapeHtml(approval.action_type)}</dd>
        <dt>Reason</dt><dd>${escapeHtml(approval.reason)}</dd>
        <dt>Item Refund (net of restock fee)</dt><dd>${formatMoney(itemRefund)}</dd>
        <dt>Restocking Fee Deducted</dt><dd>-${formatMoney(approval.restocking_fee)}</dd>
        <dt>Shipping Refunded</dt><dd>${formatMoney(approval.shipping_refunded)}</dd>
        <dt>Tax Refunded</dt><dd>${formatMoney(approval.tax_refunded)}</dd>
        <dt class="breakdown-total">Total Authorized</dt>
        <dd class="breakdown-total">${formatMoney(approval.calculated_amount)}</dd>
      </dl>
      <div class="modal-meta-block">
        <p><strong>Approval ID:</strong> <span class="mono">${escapeHtml(approval.approval_id)}</span></p>
        <p><strong>Idempotency Key:</strong> <span class="mono">${escapeHtml(approval.idempotency_key)}</span></p>
        <p><strong>Policy Citations:</strong> ${cites || "—"}</p>
        <p><strong>Chaos Mode:</strong> <span class="mono">${state.chaosMode ? "ARMED" : "OFF"}</span></p>
      </div>
    `;

    el.modalResult.className = "modal-result hidden";
    el.modalResult.innerHTML = "";
    el.modalConfirmBtn.disabled = false;
    el.modalRejectBtn.disabled = false;
    el.modalReplayBtn.classList.add("hidden");
    el.modal.classList.remove("hidden");
  }

  function closeApprovalModal() {
    el.modal.classList.add("hidden");
    state.activeApproval = null;
  }

  async function executeApprovalConfirm(isReplay) {
    if (!state.activeApproval) return;
    const apr = state.activeApproval;
    el.modalConfirmBtn.disabled = true;
    el.modalReplayBtn.disabled = true;

    try {
      const res = await fetch(`/api/approvals/${encodeURIComponent(apr.approval_id)}/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved_by: "human_operator", chaos_mode: state.chaosMode }),
      });
      const data = await res.json();
      const result = data.result || {};

      let cls = "is-success";
      if (result.partial_failure || result.escalation_required) cls = "is-warning";
      else if (!data.ok && !result.already_processed) cls = "is-error";

      let retryHtml = "";
      if (result.retry_attempts && result.retry_attempts.length > 0) {
        retryHtml =
          '<ul class="retry-list">' +
          result.retry_attempts
            .map(
              (a) =>
                `<li>attempt ${a.attempt}: ${escapeHtml(a.status)} (backoff=${a.backoff_seconds}s) — ${escapeHtml(a.detail)}</li>`
            )
            .join("") +
          "</ul>";
      }

      const heading = isReplay
        ? "Idempotency Replay Result"
        : result.already_processed
        ? "Duplicate Blocked"
        : result.partial_failure
        ? "Partial Failure Flagged"
        : result.executed
        ? "Refund Executed"
        : "Execution Halted";

      el.modalResult.className = `modal-result ${cls}`;
      el.modalResult.innerHTML = `
        <strong>${heading}:</strong> ${escapeHtml(result.message || data.error || "Done.")}
        ${retryHtml}
      `;
      el.modalResult.classList.remove("hidden");
      if (el.modalScroll) {
        el.modalScroll.scrollTop = el.modalScroll.scrollHeight;
      }

      el.modalRejectBtn.disabled = true;
      el.modalReplayBtn.classList.remove("hidden");
      el.modalReplayBtn.disabled = false;

      appendMessage(
        result.partial_failure || result.escalation_required ? "error" : "agent",
        `${heading} for \`${apr.order_id}\`: ${result.message || data.error || ""}`
      );
      const retryCount = Math.max(0, (result.retry_attempts || []).length - 1);
      const gwEvent = {
        step: "exec",
        type: "gateway",
        label: `execute_refund(${apr.order_id})`,
        status: result.partial_failure ? "partial_failure" : result.escalation_required ? "error" : "ok",
        retries: retryCount,
        duration_ms: null,
        detail: {
          status: result.status,
          idempotency_key: result.idempotency_key,
          already_processed: Boolean(result.already_processed),
          retry_attempts: result.retry_attempts || [],
        },
      };
      renderTrace([...state.lastTrace, gwEvent], el.stepsUsedLabel.textContent.split(" ")[0]);
      await refreshAll();
    } catch (err) {
      el.modalResult.className = "modal-result is-error";
      el.modalResult.textContent = "Request failed: " + err.message;
      el.modalResult.classList.remove("hidden");
      if (el.modalScroll) {
        el.modalScroll.scrollTop = el.modalScroll.scrollHeight;
      }
      el.modalConfirmBtn.disabled = false;
    }
  }

  async function rejectApprovalAction(approvalId) {
    try {
      await fetch(`/api/approvals/${encodeURIComponent(approvalId)}/reject`, {
        method: "POST",
      });
      if (state.activeApproval && state.activeApproval.approval_id === approvalId) {
        closeApprovalModal();
      }
      appendMessage("agent", `Approval \`${approvalId}\` was rejected. No database changes were made.`);
      await refreshAll();
    } catch (err) {
      appendMessage("error", "Reject failed: " + err.message);
    }
  }

  async function sendMessage(text) {
    const clean = text.trim();
    if (!clean || state.isSending) return;

    state.isSending = true;
    el.sendBtn.disabled = true;
    el.sendBtn.textContent = "Working...";
    appendMessage("user", clean);
    el.chatInput.value = "";

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId, message: clean }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Server returned ${res.status}`);
      }
      appendMessage("agent", data.reply, { approval: data.pending_approval });
      renderTrace(data.trace || [], data.steps_used);
      await refreshAll();
    } catch (err) {
      appendMessage(
        "error",
        "Request failed (" + err.message + "). Please retry or escalate to an operator."
      );
    } finally {
      state.isSending = false;
      el.sendBtn.disabled = false;
      el.sendBtn.textContent = "Send";
      el.chatInput.focus();
    }
  }

  function bindEvents() {
    el.chaosToggle.addEventListener("click", () => toggleChaos());

    el.resetSessionBtn.addEventListener("click", async () => {
      await fetch(`/api/chat/${encodeURIComponent(state.sessionId)}/reset`, { method: "POST" }).catch(() => {});
      state.sessionId = makeSessionId();
      el.sessionIdLabel.textContent = state.sessionId;
      renderWelcome();
      renderTrace([], 0);
    });

    el.chatForm.addEventListener("submit", (e) => {
      e.preventDefault();
      sendMessage(el.chatInput.value);
    });

    el.chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage(el.chatInput.value);
      }
    });

    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const preset = PRESETS[btn.dataset.preset];
        if (!preset) return;
        if (preset.chaos && !state.chaosMode) {
          await toggleChaos(true);
        }
        sendMessage(preset.prompt);
      });
    });

    el.tabOrders.addEventListener("click", () => {
      state.activeTab = "orders";
      el.tabOrders.classList.add("is-active");
      el.tabOrders.setAttribute("aria-selected", "true");
      el.tabRefunds.classList.remove("is-active");
      el.tabRefunds.setAttribute("aria-selected", "false");
      el.ordersTable.classList.remove("hidden");
      el.refundsTable.classList.add("hidden");
      el.orderFilters.classList.remove("hidden");
    });

    el.tabRefunds.addEventListener("click", () => {
      state.activeTab = "refunds";
      el.tabRefunds.classList.add("is-active");
      el.tabRefunds.setAttribute("aria-selected", "true");
      el.tabOrders.classList.remove("is-active");
      el.tabOrders.setAttribute("aria-selected", "false");
      el.refundsTable.classList.remove("hidden");
      el.ordersTable.classList.add("hidden");
      el.orderFilters.classList.add("hidden");
    });

    document.querySelectorAll(".filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        state.orderFilter = btn.dataset.filter;
        renderOrdersTable();
      });
    });

    el.refreshLedgerBtn.addEventListener("click", refreshAll);

    el.modalCloseBtn.addEventListener("click", closeApprovalModal);
    el.modal.addEventListener("click", (e) => {
      if (e.target === el.modal) closeApprovalModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !el.modal.classList.contains("hidden")) {
        closeApprovalModal();
      }
    });
    el.modalConfirmBtn.addEventListener("click", () => executeApprovalConfirm(false));
    el.modalReplayBtn.addEventListener("click", () => executeApprovalConfirm(true));
    el.modalRejectBtn.addEventListener("click", () => {
      if (state.activeApproval) rejectApprovalAction(state.activeApproval.approval_id);
    });
  }

  function init() {
    el.sessionIdLabel.textContent = state.sessionId;
    renderWelcome();
    bindEvents();
    refreshAll();
  }

  init();
})();
