/* One decision card. Chat, evidence and settings are secondary surfaces. */
const agentDialog = document.createElement("dialog");
agentDialog.id = "agentDialog";
agentDialog.innerHTML =
  '<div class="dialog-head"><h2>Discuss the next step</h2><button data-close-dialog aria-label="Close discussion">Close</button></div><div id="decisionReason"></div><div id="agentDiscussion"></div>';
document.body.append(agentDialog);
const agentPanel = $("agentDiscussion");
agentPanel.innerHTML = `<div id="agentLimitNotice" role="status"></div><form id="agentForm"><select id="agentMode" aria-label="Agent role" hidden><option value="discovery">Discovery</option><option value="adviser">Adviser</option></select><label for="agentMessage">Your question</label><textarea id="agentMessage" rows="3" maxlength="4000" required placeholder="What should we test next, and why?"></textarea><input id="agentFresh" type="checkbox" hidden><button class="primary" id="agentSend">Send</button></form><p id="agentActivity" role="status"></p><details><summary>Conversation history</summary><div id="agentHistory"></div></details>`;
const agentConfigText = document.createElement("p");
agentConfigText.id = "agentConfig";
$("aiModel").append(agentConfigText);
let agentCampaign = "",
  agentSerial = "",
  agentWorking = false,
  proposalSerial = "",
  agentConfig = null;
let chosenAction = "run_design",
  decisionShown = "",
  pendingPhase = "",
  pendingAction = "";
const actionNames = {
  run_design: "Design panel",
  manual_af3: "AF3 panel",
  prepare_wetlab: "Wet-lab package",
};
function entryById(id) {
  return window.agentState?.messages.find((m) => m.id === id);
}
function recommendedProposal() {
  return entryById(window.agentState?.recommended_decision_id);
}
function activeProposal(action = chosenAction) {
  return entryById(window.agentState?.decision_options?.[action]?.id);
}
function latestAttempt(action = chosenAction) {
  return [...(window.agentState?.messages || [])]
    .reverse()
    .find((m) => m.mode === "decision" && m.preferred === action);
}
window.positionAgent = () => {
  $("agentMode").value = workflowStep === "discover" ? "discovery" : "adviser";
};
function planFields(s) {
  const target = current?.case.metadata?.roles?.find((r) =>
    r.role.toLowerCase().includes("target"),
  );
  const surface = Object.values(current?.evidence || {}).find(
    (e) => e.operation === "target_surface" && e.target_chain === s.chain,
  );
  const mappedHotspots = surface
    ? s.hotspots.map((id) => surface.residue_map.find((r) => r.residue === id)?.author_residue || "unmapped")
    : null;
  return `<table class="parameter-table"><tbody>${[
    [
      "Target",
      `${target?.name || "Target"} · ${s.chain}:${s.first_residue}–${s.last_residue}`,
    ],
    [surface ? "Hotspots (prepared IDs)" : "Hotspots", s.hotspots.join(", ")],
    ...(mappedHotspots ? [["Original structure IDs", `${s.chain}: ${mappedHotspots.join(", ")}`]] : []),
    ["Backbones", s.backbones],
    ["Sequences / backbone", s.sequences_per_backbone],
    ["Total sequences", s.backbones * s.sequences_per_backbone],
    ["Sampling temperature", s.sampling_temperature ?? 0.1],
    ["Binder length", `${s.binder_min_length}–${s.binder_max_length}`],
    ["Seed", s.seed],
    ["Pipeline", "RFdiffusion → ProteinMPNN → Boltz"],
  ]
    .map(([k, v]) => `<tr><th>${k}</th><td>${escapeText(v)}</td></tr>`)
    .join("")}</tbody></table>`;
}
function changesText(s) {
  return `Test ${s.backbones} backbone${s.backbones === 1 ? "" : "s"} and ${s.backbones * s.sequences_per_backbone} sequences.`;
}
function panelFields(p) {
  return `<table class="parameter-table"><tbody><tr><th>Pairs</th><td>${p.members.length}</td></tr>${p.seeds ? `<tr><th>Seeds</th><td>${p.seeds.join(", ")}</td></tr><tr><th>Predictions</th><td>${p.predictions}</td></tr><tr><th>Session</th><td>One warm AF3 session</td></tr>` : ""}</tbody></table><ul>${p.members.map((m) => `<li>${escapeText(m.label)} <small>${m.kind === "reference_control" ? "Control" : "Design"}</small></li>`).join("")}</ul><p class="muted">${p.kind === "manual_af3" ? (p.members.every((m) => m.kind === "reference_control") ? "Tests the predictor with a known binder. Download only; manual launch is separate." : "Download only; manual AF3 launch is separate.") : "For lab testing; binding has not been measured."}</p>`;
}
function decisionSummary(m) {
  const panel = m.panel;
  if (
    panel?.kind === "manual_af3" &&
    panel.members.every((x) => x.kind === "reference_control") &&
    af3Rows.some((r) => r.result && !r.result.criterion.passed)
  )
    return `Repeat the known-binder test ${panel.seeds.length} times in AF3 to see whether it places the binder correctly.`;
  return m.answer.summary;
}
window.agentActivityState = () => ({
  busy: agentWorking,
  label:
    pendingPhase === "discovery"
      ? "Agent analyzing target"
      : pendingPhase === "review"
        ? "Agent reviewing results"
        : "Agent answering your question",
});
window.renderProposal = () => {
  window.renderActivity?.();
  const a = window.agentState;
  if (!current || a?.campaign_id !== current.id) return;
  const recommendation = recommendedProposal();
  if (recommendation && recommendation.id !== decisionShown) {
    decisionShown = recommendation.id;
    chosenAction = recommendation.answer.action;
  }
  const m = activeProposal(),
    option = a.decision_options?.[chosenAction],
    attempt = latestAttempt();
  const ready = !!(m && option?.current);
  const recommended = a.decision_current ? recommendation?.answer?.action : "";
  const busy =
    (agentWorking &&
      pendingPhase === "review" &&
      pendingAction === chosenAction) ||
    attempt?.status === "analyzing";
  const signature = JSON.stringify([
    m,
    recommended,
    option,
    attempt?.id,
    chosenAction,
    busy,
    a.review_limits,
    window.readinessState,
    scientificRuns[0]?.status,
    Date.now() / 1000 >= a.deadline,
  ]);
  if (signature === proposalSerial) {
    renderDiscovery();
    return;
  }
  proposalSerial = signature;
  const selector = `<label class="action-picker"><span class="sr-only">Next action</span><select id="decisionType" aria-label="Next action">${Object.entries(
    actionNames,
  )
    .map(
      ([k, v]) =>
        `<option value="${k}" ${k === chosenAction ? "selected" : ""}>${v}${k === recommended ? " · Recommended" : ""}</option>`,
    )
    .join("")}</select></label>`;
  let content = "",
    action = "";
  if (busy) content = '<p role="status">Reviewing saved results…</p>';
  else if (ready) {
    content = `<p class="recommendation-sentence">${escapeText(decisionSummary(m))}</p>${m.settings ? planFields(m.settings) : panelFields(m.panel)}`;
    action = m.settings
      ? `<button class="primary" data-accept-run ${m.run_id || scientificRuns.some((r) => ["running", "blocked"].includes(r.status)) ? "disabled" : ""}>Accept &amp; run</button><button data-preview>Review panel</button>`
      : `<button class="primary" data-package>${chosenAction === "manual_af3" ? "Download AF3 test plan" : "Download wet-lab plan"}</button>`;
  } else if (a.action_availability?.[chosenAction]) {
    content = `<p class="muted">${escapeText(a.action_availability[chosenAction])}</p>`;
    action = '<button class="primary" disabled>Not ready</button>';
  } else {
    const missing =
      option && !option.current
        ? "Results changed; this panel needs a new review."
        : `No ${actionNames[chosenAction].toLowerCase()} has been prepared for the current results.`;
    const blocked = a.review_limits && !a.review_limits.available;
    content = `<p class="muted">${missing}</p>${blocked ? `<p class="action-blocker"><strong>Review paused.</strong> ${escapeText(a.review_limits.message)}</p>` : attempt?.status === "blocked" ? `<p class="action-blocker">${escapeText(attempt.error)}</p>` : ""}`;
    action = blocked
      ? reviewRecoveryButton(a.review_limits, "primary")
      : `<button class="primary" data-recommend>Prepare ${chosenAction === "manual_af3" ? "AF3 panel" : actionNames[chosenAction].toLowerCase()}</button>`;
  }
  $("currentRecommendation").innerHTML =
    `<div class="block-heading"><h2>Next action</h2>${recommended && !busy ? `<span class="badge">${chosenAction === recommended ? "Agent suggests" : "Saved"}: ${actionNames[recommended]}</span>` : ""}</div>${selector}${content}<div class="actions">${action}<button class="text-button" data-discuss>Discuss</button></div><p id="decisionNotice" role="status"></p>`;
  $("decisionType").onchange = (e) => {
    chosenAction = e.target.value;
    proposalSerial = "";
    renderProposal();
  };
  const design = activeProposal("run_design"),
    designReady = !!a.decision_options?.run_design?.current;
  $("manualPreparation").hidden = !!(designReady && design?.settings);
  if (designReady && design?.settings) {
    const issue = design.run_id
      ? "This plan has already run."
      : scientificRuns.some((r) => ["running", "blocked"].includes(r.status))
        ? "Resolve the current run first."
        : "";
    $("planPreview").innerHTML =
      `<h3>${design.accepted ? "Saved experiment" : "Proposed experiment"}</h3><p>${escapeText(design.answer.summary)}</p>${planFields(design.settings)}<div data-campaign-budget></div><div data-readiness></div>${issue ? `<p class="action-blocker">${issue}</p>` : ""}<div class="actions"><button id="executePlan" class="primary" ${issue || !window.readinessState?.ready ? "disabled" : ""}>Review and start</button><button class="text-button" data-edit-plan>Edit</button><button class="text-button" data-save-plan ${design.accepted ? "disabled" : ""}>${design.accepted ? "Saved" : "Save only"}</button></div><p id="planActionNotice" role="status"></p><div id="editPlanHome"></div>`;
  } else
    $("planPreview").innerHTML =
      scientificRuns.length
      ? '<h3>Prepare the next experiment</h3><p>Review the saved results before proposing another round.</p><button data-step="review" class="primary">Go to Results</button>'
      : '<h3>Prepare your first experiment</h3><p>Confirm your target, then ask the adviser to prepare a design plan.</p><button data-step="discover" class="primary">Go to Target</button>';
  window.renderReadiness?.();
  window.renderBudgetCards?.();
  window.renderNavigation?.();
  renderDiscovery();
};
function renderDiscovery() {
  const a = window.agentState;
  if (!current || a?.campaign_id !== current.id) return;
  const m = activeProposal("run_design"),
    prepared =
      m?.phase === "discovery" && a.decision_options?.run_design?.current;
  const button = $("discoverRecommend"),
    busy = agentWorking && pendingPhase === "discovery";
  button.textContent = busy
    ? "Analyzing target…"
    : prepared
      ? "Continue to Design plan"
      : "Prepare design plan";
  button.disabled = busy || (!prepared && a.review_limits?.available === false);
  const status = $("discoveryDecisionStatus");
  if (busy) status.textContent = "Checking target mapping and source controls.";
  else if (prepared)
    status.textContent = "Your plan is ready. Continue to Design plan to review the proposed experiment and budget.";
  else if (a.review_limits && !a.review_limits.available)
    status.innerHTML = `<span class="muted">${escapeText(a.review_limits.message)}</span> ${reviewRecoveryButton(a.review_limits)}`;
  else status.textContent = "Uses the AI adviser within your campaign budget. Preparing a plan does not start binder generation.";
}
function reviewRecoveryButton(limit, style = "text-button") {
  if (limit?.reasons?.some(reason => reason.includes("AI connection")))
    return `<button class="${style}" data-connections>Open connections</button>`;
  if (limit?.unreserved_usd < limit?.per_review_usd)
    return `<button class="${style}" data-budget-settings>Edit budget</button>`;
  return `<button class="${style}" data-allowance>Renew AI review permission</button>`;
}
function updateAgentAvailability() {
  const limit = window.agentState?.review_limits;
  $("agentLimitNotice").innerHTML =
    limit && !limit.available
      ? `<p class="action-blocker">${escapeText(limit.message)} ${reviewRecoveryButton(limit)}</p>`
      : "";
  $("agentSend").disabled = agentWorking || limit?.available === false;
  renderBudget();
  window.renderBudgetCards?.();
  window.renderActivity?.();
}
function renderAgent(s) {
  window.agentState = s;
  updateAgentAvailability();
  const serial = JSON.stringify(s);
  if (serial !== agentSerial) {
    agentSerial = serial;
    $("agentHistory").innerHTML = s.messages
      .filter((m) => m.mode !== "decision")
      .map(
        (m) =>
          `<article><p class="muted">${escapeText(m.user)}</p><p>${escapeText(m.answer?.summary || m.error || m.status)}</p></article>`,
      )
      .join("");
    const decision = recommendedProposal();
    const last = s.messages
      .filter(
        (m) => m.mode !== "decision" && (!decision || m.time > decision.time),
      )
      .at(-1);
    $("agentActivity").textContent = last?.answer?.summary || "";
  }
  renderProposal();
  window.renderWorkspace?.(current, scientificRuns);
}
async function refreshAgents() {
  if (!current) return;
  if (agentCampaign !== current.id) {
    agentCampaign = current.id;
    agentSerial = "";
    proposalSerial = "";
    decisionShown = "";
    $("agentMessage").value = "";
  }
  const id = current.id,
    s = await api("/api/agents/" + id);
  if (current?.id === id) renderAgent(s);
}
function discuss() {
  positionAgent();
  const m = activeProposal() || recommendedProposal();
  $("decisionReason").innerHTML = m?.answer
    ? `<details><summary>Why this recommendation</summary><p>${escapeText(m.answer.rationale)}</p>${m.answer.decision_test ? `<p><strong>Test:</strong> ${escapeText(m.answer.decision_test.measurement)}</p><p><strong>If supported:</strong> ${escapeText(m.answer.decision_test.if_supported)}</p><p><strong>Otherwise:</strong> ${escapeText(m.answer.decision_test.otherwise)}</p>` : ""}<p class="muted">Original agent wording: ${escapeText(m.answer.summary)}</p></details>`
    : "";
  agentDialog.showModal();
  $("agentMessage").focus();
}
async function requestDecision() {
  if (agentWorking) return;
  const id = current.id,
    phase = workflowStep === "discover" ? "discovery" : "review";
  const preferred = phase === "discovery" ? "run_design" : chosenAction;
  if (phase === "discovery") {
    const m = activeProposal("run_design");
    if (
      m?.phase === "discovery" &&
      window.agentState?.decision_options?.run_design?.current
    ) {
      showPanel("plan");
      return;
    }
  }
  if (window.agentState?.review_limits?.available === false) {
    if (phase === "discovery") renderDiscovery();
    else {
      proposalSerial = "";
      renderProposal();
    }
    return;
  }
  agentWorking = true;
  pendingPhase = phase;
  pendingAction = preferred;
  proposalSerial = "";
  renderProposal();
  try {
    await api("/api/agents/recommend", {
      campaign_id: id,
      phase,
      preferred,
      request_id: crypto.randomUUID().replaceAll("-", ""),
    });
    if (current?.id === id) await refreshAgents();
  } catch (e) {
    notice(e);
  } finally {
    agentWorking = false;
    pendingPhase = "";
    pendingAction = "";
    proposalSerial = "";
    renderProposal();
    updateAgentAvailability();
  }
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.hasAttribute("data-recommend")) return requestDecision();
  if (b.hasAttribute("data-cancel-edit")) {
    $("planPreview").classList.remove("editing");
    $("editPlanHome").innerHTML = "";
    return;
  }
  if (b.hasAttribute("data-package")) {
    const m = activeProposal();
    try {
      const report = await api("/api/agents/package", {
        campaign_id: current.id,
        entry_id: m.id,
      });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        new Blob([JSON.stringify(report, null, 2)], {
          type: "application/json",
        }),
      );
      link.download = "binder-panel.json";
      link.click();
      URL.revokeObjectURL(link.href);
      $("decisionNotice").textContent =
        "Package prepared. No prediction or order submitted.";
    } catch (e) {
      $("decisionNotice").textContent = e.message;
    }
  }
});
function editPlan() {
  const m = activeProposal("run_design");
  if (!m?.settings) return;
  showPanel("plan");
  const s = m.settings;
  $("planPreview").classList.add("editing");
  $("editPlanHome").innerHTML =
    `<form id="editPlanForm"><h3>Edit the next plan</h3><p>Target construct stays fixed. This is recorded as a researcher edit.</p><label>Hotspot residue IDs<input id="editHotspots" value="${s.hotspots.map(escapeText).join(", ")}" required></label><div class="form-grid">${[
      ["backbones", "Backbones", s.backbones, 1, 2],
      ["sequences", "Sequences per backbone", s.sequences_per_backbone, 1, 2],
      ["seed", "Seed", s.seed, 0, 2147483647],
      [
        "sampling_temperature",
        "Sampling temperature",
        s.sampling_temperature ?? 0.1,
        0.01,
        1,
      ],
      [
        "binder_min_length",
        "Minimum binder length",
        s.binder_min_length,
        20,
        300,
      ],
      [
        "binder_max_length",
        "Maximum binder length",
        s.binder_max_length,
        20,
        300,
      ],
    ]
      .map(
        ([id, label, v, min, max]) =>
          `<label>${label}<input type="number" id="edit-${id}" step="${id === "sampling_temperature" ? "0.01" : "1"}" min="${min}" max="${max}" value="${v}" required></label>`,
      )
      .join(
        "",
      )}</div><button class="primary">Save changes</button><button type="button" class="text-button" data-cancel-edit>Cancel</button></form>`;
  $("editPlanForm").onsubmit = async (e) => {
    e.preventDefault();
    const changes = {
      hotspots: $("editHotspots")
        .value.split(",")
        .map((x) => x.trim())
        .filter(Boolean),
    };
    for (const k of [
      "backbones",
      "sequences",
      "seed",
      "sampling_temperature",
      "binder_min_length",
      "binder_max_length",
    ])
      changes[k] = $("edit-" + k).valueAsNumber;
    try {
      await api("/api/agents/revise", {
        campaign_id: current.id,
        entry_id: m.id,
        changes,
      });
      $("planPreview").classList.remove("editing");
      await refreshAgents();
    } catch (e) {
      $("planActionNotice").textContent = e.message;
    }
  };
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.hasAttribute("data-allowance")) {
    const forDiscussion = agentDialog.open;
    if (forDiscussion) agentDialog.close();
    return openBudgetReview(!forDiscussion);
  }
  if (b.hasAttribute("data-budget-settings")) {
    return window.openCampaignBudget();
  }
  if (b.hasAttribute("data-discuss")) return discuss();
  if (b.hasAttribute("data-preview")) {
    showPanel("plan");
    return;
  }
  if (b.hasAttribute("data-edit-plan")) return editPlan();
  if (b.id === "executePlan" || b.hasAttribute("data-accept-run"))
    return openRunApproval();
  const m = activeProposal("run_design");
  if (!m || agentWorking) return;
  if (
    b.id === "executePlan" ||
    b.hasAttribute("data-save-plan") ||
    b.hasAttribute("data-agent-finish")
  ) {
    agentWorking = true;
    b.disabled = true;
    try {
      const s = await api(
        b.id === "executePlan" ? "/api/agents/execute" : "/api/agents/accept",
        {
          campaign_id: current.id,
          entry_id: m.id,
          save_only: b.hasAttribute("data-save-plan"),
        },
      );
      await refreshAgents();
      show(await api("/api/campaigns/" + current.id));
      await refreshScience();
      if (b.id === "executePlan") showPanel("run");
      else if ($("planActionNotice"))
        $("planActionNotice").textContent =
          "Plan saved. Nothing has started; Start this round remains available.";
    } catch (e) {
      if ($("planActionNotice")) $("planActionNotice").textContent = e.message;
      else notice(e);
    } finally {
      agentWorking = false;
      b.disabled = false;
    }
  }
});
const runApproval = document.createElement("dialog");
runApproval.id = "runApproval";
document.body.append(runApproval);
async function openRunApproval() {
  try {
    const readiness = await window.refreshReadiness();
    if (!readiness.ready) {
      showPanel("plan");
      return;
    }
  } catch (err) { notice(err); return; }
  const plan = activeProposal("run_design"),
    a = window.agentState;
  if (!plan || agentWorking) return;
  const limit = a.review_limits,
    reservation = 4 * agentConfig.profile.reservation_usd;
  const reviewCap = Math.max(
    a.profile.max_agent_cost_usd,
    a.reserved_usd + reservation,
  );
  const available =
    limit.total_cap_usd -
    limit.scientific_reserved_usd -
    limit.af3_reserved_usd -
    reviewCap;
  const grant = plan.run_authorization;
  const science = grant ? grant.science_spec : a.science_protocol;
  const fold = science?.fold || (grant ? grant.fold_protocol : a.folding_protocol);
  const candidates =
    plan.settings.backbones * plan.settings.sequences_per_backbone;
  const panelJobs = candidates * (science?.panel.targets?.length || 0);
  const needed = plan.settings.backbones + candidates * (fold ? 2 : 1) + panelJobs;
  const expired = grant && grant.deadline <= Date.now() / 1000;
  runApproval.innerHTML = `<div class="dialog-head"><h2>Start one design round</h2><button data-close-dialog aria-label="Close run approval">Close</button></div>${planFields(plan.settings)}<table class="parameter-table"><tbody><tr><th>Campaign limit</th><td>${money(limit.total_cap_usd)} <button type="button" class="text-button" data-budget-settings>Edit budget</button></td></tr><tr><th>Available for design</th><td>Up to ${money(Math.max(0, available))}</td></tr><tr><th>New submissions</th><td>${needed}: ${plan.settings.backbones} backbone + ${fold ? `${candidates} folding + ` : ""}${candidates} complex predictions</td></tr><tr><th>Folding</th><td>${fold ? `${fold.samples} samples per binder · ${fold.samples * candidates} total` : "Not included in this saved approval"}</td></tr><tr><th>Results review</th><td>Up to 4 AI calls / ${money(reservation)} / 5 minutes</td></tr></tbody></table><form id="approveRunForm"><label>Run time limit (minutes)<input id="runMinutes" type="number" min="2" max="60" value="${grant ? grant.seconds / 60 : 30}" ${grant ? "readonly" : ""} required></label><p class="muted">One round, then an agent review. The next round needs your approval. AF3 stays optional and manual.</p><button class="primary" ${available <= 0 || expired ? "disabled" : ""}>Approve and start round</button><p id="runApprovalStatus" role="status">${expired ? "This run approval expired. Prepare a fresh design panel." : available <= 0 ? "Update the campaign budget to leave room for design." : ""}</p></form>`;
  runApproval.showModal();
  if (science) runApproval.querySelector("tbody").insertAdjacentHTML("beforeend", `<tr><th>Complex samples</th><td>${science.complex.samples} per candidate · ${science.complex.samples * candidates} total</td></tr><tr><th>Binding-site placement</th><td>${science.site.role === "diagnostic" ? "Measure every sample; diagnostic only" : "Every sample must meet the saved rule"}</td></tr><tr><th>Occlusion</th><td>${escapeText(science.occlusion.role === "not_applicable" ? science.occlusion.reason : `${science.occlusion.references.length} receptor references for every complex sample`)}</td></tr><tr><th>Selectivity / breadth</th><td>${escapeText(science.panel.role === "not_applicable" ? science.panel.reason : `${science.panel.targets.length} targets per candidate · ${panelJobs} submissions`)}</td></tr><tr><th>Selection</th><td>${science.selection.authority ? escapeText(science.selection.authority.replaceAll("_", " ")) : "Measurements only; selection policy still needs review"}</td></tr>`);
  const id = current.id;
  $("approveRunForm").onsubmit = async (e) => {
    e.preventDefault();
    agentWorking = true;
    window.renderActivity?.();
    const button = e.target.querySelector("button");
    button.disabled = true;
    try {
      await api("/api/agents/execute", {
        campaign_id: id,
        entry_id: plan.id,
        allowance: {
          seconds: Number($("runMinutes").value) * 60,
          expected_cap_usd: limit.total_cap_usd,
          fold_protocol: fold || null,
          science_spec: science || null,
        },
      });
      runApproval.close();
      await refreshAgents();
      show(await api("/api/campaigns/" + id));
      await refreshScience();
      showPanel("run");
    } catch (err) {
      $("runApprovalStatus").textContent = err.message;
    } finally {
      agentWorking = false;
      button.disabled = false;
      window.renderActivity?.();
    }
  };
}
$("agentForm").onsubmit = async (e) => {
  e.preventDefault();
  if (agentWorking || !current) return;
  agentWorking = true;
  window.renderActivity?.();
  $("agentSend").disabled = true;
  $("agentActivity").textContent = "Reviewing…";
  const id = current.id;
  try {
    const s = await api("/api/agents/ask", {
      campaign_id: id,
      mode: $("agentMode").value,
      message: $("agentMessage").value,
      request_id: crypto.randomUUID().replaceAll("-", ""),
      fresh: $("agentFresh").checked,
    });
    if (current?.id === id) {
      await refreshAgents();
      $("agentMessage").value = "";
      const last = s.messages.at(-1);
      $("agentActivity").textContent =
        last.error || (last.answer ? last.answer.summary : "Response saved.");
    }
  } catch (e) {
    $("agentActivity").textContent = e.message;
  } finally {
    agentWorking = false;
    updateAgentAvailability();
  }
};
const renewal = document.createElement("section");
renewal.className = "settings-card";
renewal.id = "continuationBox";
renewal.innerHTML = `<h2>Campaign budget</h2><p class="utility-scope"></p><div id="reviewBudgetStatus"></div><button data-budget-settings>Edit budget</button><button class="text-button" data-allowance>Renew AI review permission</button><div id="reviewBudgetDetails"></div>`;
$("connectionHome").append(renewal);
const money = (n) => `$${Number(n || 0).toFixed(2)}`;
function renderBudget() {
  const limit = window.agentState?.review_limits;
  if (!limit || !$("reviewBudgetStatus")) return;
  $("reviewBudgetStatus").innerHTML =
    `<p><strong>${money(limit.total_cap_usd)} campaign cap</strong> · ${money(limit.unreserved_usd)} available</p>`;
  $("reviewBudgetDetails").innerHTML = `<table><tbody>${[
    ["Design and control predictions", money(limit.scientific_reserved_usd)],
    ["AI reviews", money(limit.agent_reserved_usd)],
    ["AF3 reservation retained", money(limit.af3_reserved_usd)],
    ["AI calls used", `${limit.calls_used} / ${limit.calls_limit}`],
    [
      "Review permission",
      limit.deadline && Date.now() / 1000 >= limit.deadline
        ? "Expired"
        : "Within time limit",
    ],
  ]
    .map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`)
    .join(
      "",
    )}</tbody></table><p class="muted">Reservations are not invoices. Previous usage and AF3 reservations remain counted.</p>`;
}
const budgetDialog = document.createElement("dialog");
budgetDialog.id = "budgetDialog";
budgetDialog.innerHTML = `<div class="dialog-head"><h2>Renew AI review permission</h2><button data-close-dialog aria-label="Close budget">Close</button></div><p id="budgetExplanation"></p><form id="budgetApprovalForm"><label>Campaign cap ($)<input id="newCampaignCap" type="number" min="0.01" max="100" step="0.01" required></label><p id="budgetScope"></p><p id="budgetDelta" class="muted"></p><button class="primary" id="approveReviewBudget"></button><p id="budgetApprovalStatus" role="status"></p></form>`;
document.body.append(budgetDialog);
let budgetRequest = null;
function openBudgetReview(runAfter) {
  const limit = window.agentState?.review_limits;
  if (!limit?.per_review_usd)
    return notice(limit?.message || "Choose a configured campaign first.");
  const phase = workflowStep === "discover" ? "discovery" : "review";
  const preferred = phase === "discovery" ? "run_design" : chosenAction;
  const cost = 2 * limit.per_review_usd;
  budgetRequest = {
    campaign_id: current.id,
    request_id: crypto.randomUUID().replaceAll("-", ""),
    expected_cap_usd: limit.total_cap_usd,
    review_reservation_usd: cost,
    phase,
    preferred,
    runAfter,
  };
  $("budgetExplanation").textContent =
    `${money(limit.unreserved_usd)} available within the ${money(limit.total_cap_usd)} cap. Previous usage stays counted.`;
  $("newCampaignCap").value = Math.min(
    100,
    limit.total_cap_usd + (limit.unreserved_usd < cost ? 5 : 0),
  );
  $("newCampaignCap").min = limit.total_cap_usd;
  $("budgetScope").textContent =
    `One review: up to 4 AI calls, ${money(cost)}, and 5 minutes. No binder generation or AF3 launch.`;
  $("approveReviewBudget").textContent = runAfter
    ? `Approve and prepare ${preferred === "manual_af3" ? "AF3 panel" : actionNames[preferred].toLowerCase()}`
    : "Approve review allowance";
  $("budgetApprovalStatus").textContent = "";
  updateBudgetPreview();
  budgetDialog.showModal();
}
function updateBudgetPreview() {
  if (!budgetRequest) return;
  const cap = Number($("newCampaignCap").value),
    delta = cap - budgetRequest.expected_cap_usd;
  $("budgetDelta").textContent =
    delta > 0
      ? `Raises the total cap by ${money(delta)}. Nothing is charged for changing this limit.`
      : "Keeps the current campaign cap.";
  $("approveReviewBudget").disabled =
    !Number.isFinite(cap) || delta < 0 || cap > 100;
}
$("newCampaignCap").oninput = () => {
  if (budgetRequest)
    budgetRequest.request_id = crypto.randomUUID().replaceAll("-", "");
  updateBudgetPreview();
};
$("budgetApprovalForm").onsubmit = async (e) => {
  e.preventDefault();
  const request = { ...budgetRequest },
    cap = Number($("newCampaignCap").value);
  $("approveReviewBudget").disabled = true;
  try {
    if (current?.id !== request.campaign_id)
      throw new Error("Campaign changed; reopen the budget preview.");
    await api("/api/agents/authorize-review", {
      campaign_id: request.campaign_id,
      request_id: request.request_id,
      expected_cap_usd: request.expected_cap_usd,
      total_cap_usd: cap,
      review_reservation_usd: request.review_reservation_usd,
    });
    if (current?.id !== request.campaign_id)
      throw new Error(
        "Allowance saved for the original campaign; no review started.",
      );
    await refreshAgents();
    budgetDialog.close();
    if (request.runAfter) {
      chosenAction = request.preferred;
      showPanel(request.phase === "discovery" ? "discover" : "review");
      await requestDecision();
    }
  } catch (err) {
    $("budgetApprovalStatus").textContent = err.message;
  } finally {
    $("approveReviewBudget").disabled = false;
  }
};
api("/api/agent-config")
  .then((s) => {
    agentConfig = s;
    updateAgentAvailability();
    $("agentConfig").innerHTML = s.profile
      ? `<strong>Model</strong> ${escapeText(s.profile.model)}`
      : escapeText(s.error || "Model not configured");
  })
  .catch(notice);
positionAgent();
refreshAgents().catch(notice);
setInterval(() => refreshAgents().catch(notice), 1500);
