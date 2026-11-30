/* One visible journey; readiness and budget changes never start provider work. */
const workflowLabels = {
  setup: ["1 · Campaign brief", "Describe what the binder should do. Next, choose its target structure."],
  discover: ["2 · Target", "Confirm the structure and chain. Then prepare a design plan with the AI adviser."],
  plan: ["3 · Design plan", "Review what will run, why, the campaign budget and installation readiness."],
  run: ["4 · Run", "Follow this approved round. Completed predictions are saved for review."],
  review: ["5 · Results", "Inspect the evidence and limitations, then decide on the next experiment."],
};
window.renderNavigation = () => {
  const [title, purpose] = workflowLabels[workflowStep] || ["Reference history", "Inspect saved sources."];
  $("workflowTitle").textContent = title;
  $("workflowPurpose").textContent = purpose;
  $("workflowLocation").textContent = `${current?.display?.name || "Campaign"} / ${title.split(" · ")[1] || title}`;
  const hasTarget = Object.keys(current?.evidence || {}).length > 0;
  const planReady = window.agentState?.campaign_id === current?.id && window.agentState?.decision_options?.run_design?.current;
  const latest = scientificRuns.find(r => r.kind !== "reference_control");
  document.querySelector(".return-loop").hidden = !latest;
  const complete = {setup: !!current, discover: hasTarget && planReady, plan: !!latest, run: !!latest && ["awaiting_review", "completed"].includes(latest.status), review: false};
  let nextShown = false;
  for (const b of document.querySelectorAll('#workflowNav > button[data-step]')) {
    const step = b.dataset.step;
    const attention = step === "plan" && planReady && window.readinessState && !window.readinessState.ready;
    let state = attention ? "Needs setup" : step === workflowStep ? "Current" : complete[step] ? "Complete" : nextShown ? "Not started" : "Next";
    if (!complete[step] && step !== workflowStep) nextShown = true;
    b.dataset.state = state.toLowerCase().replace(" ", "-");
    b.innerHTML = `<span>${workflowLabels[step][0]}</span><small>${state === "Complete" ? "✓ Complete" : state}</small>`;
    b.setAttribute("aria-current", step === workflowStep ? "step" : "false");
  }
};
window.readinessState = null;
window.renderReadiness = () => {
  const r = window.readinessState;
  for (const home of document.querySelectorAll('[data-readiness]')) {
    const wasOpen = home.querySelector('details')?.open;
    home.innerHTML = r ? `<details class="readiness-card" ${wasOpen ? "open" : ""}><summary>${r.ready ? "Ready to run" : "Before you run · setup needs attention"}</summary><p>You can save your brief now. Preparing a plan needs the AI adviser key; execution needs all items below.</p><ul>${r.local.map(c => `<li>${c.ready ? "✓" : "○"} ${escapeText(c.name)} — ${c.ready ? "Installed" : "Missing"}</li>`).join('')}${r.connections.map(c => `<li>${c.ready ? "✓" : "○"} ${escapeText(c.name)} — ${c.ready ? "Key configured" : "Key needed"}</li>`).join('')}</ul>${!r.installation_ready ? '<p>In a terminal at this checkout, run:</p><pre><code>./run.sh setup</code></pre><p>This installs the local tools once. No PROTEINMPNN_ROOT setting is needed for the standard install.</p>' : ''}<p class="muted">${escapeText(r.note)}</p><div class="actions"><button type="button" data-recheck>Recheck installation</button><button type="button" class="text-button" data-connections>Open connections</button></div></details>${!r.ready ? '<p class="action-blocker">Execution is unavailable until setup is ready. Your saved plan stays available.</p>' : ''}` : '<p role="status">Checking installation and connections…</p>';
  }
};
window.refreshReadiness = async () => {
  window.readinessState = await api('/api/readiness');
  proposalSerial = "";
  window.renderProposal?.();
  window.renderReadiness();
  window.renderNavigation();
  return window.readinessState;
};
const readinessSettings = document.createElement('section');
readinessSettings.innerHTML = '<h2>Installation and connections</h2><div data-readiness></div>';
$('connectionHome').prepend(readinessSettings);
const originalConnectionRefresh = window.refreshConnectionStatus;
window.refreshConnectionStatus = async () => { await originalConnectionRefresh(); await window.refreshReadiness(); };
window.renderBudgetCards = () => {
  const limit = window.agentState?.campaign_id === current?.id ? window.agentState?.review_limits : null;
  for (const home of document.querySelectorAll('[data-campaign-budget]')) {
    home.innerHTML = limit ? `<div class="campaign-budget"><strong>Campaign limit: ${money(limit.total_cap_usd)}</strong><span>${money(limit.unreserved_usd)} unreserved</span><button type="button" class="text-button" data-budget-settings>Edit budget</button></div><p class="muted">One cumulative limit for adviser calls and scientific work. Reservations are not invoices.</p>` : '';
  }
};
const targetBudget = document.createElement('div');
targetBudget.dataset.campaignBudget = '';
$('discoveryIntro').append(targetBudget);
const capDialog = document.createElement('dialog');
capDialog.id = 'campaignBudgetDialog';
capDialog.innerHTML = '<div class="dialog-head"><h2>Edit campaign budget</h2><button data-close-dialog aria-label="Close campaign budget">Close</button></div><p>Change the cumulative spending ceiling. This does not renew AI permission, approve a round, or submit any work. Previous reservations remain counted.</p><form id="capForm"><label>Campaign limit ($)<input id="campaignCap" type="number" step="0.01" max="100" required></label><p id="capContext"></p><p>Existing approvals remain valid, so this editor can keep or increase the limit.</p><button class="primary">Save budget</button><p id="capMessage" role="status"></p></form>';
document.body.append(capDialog);
let capRequest = null, capReturnToRun = false;
window.openCampaignBudget = () => {
  const limit = window.agentState?.review_limits;
  if (!current || !limit) return;
  capReturnToRun = runApproval.open;
  if (capReturnToRun) runApproval.close();
  capRequest = {campaign_id:current.id, expected_cap_usd:limit.total_cap_usd, request_id:crypto.randomUUID().replaceAll('-', '')};
  $('campaignCap').value = limit.total_cap_usd;
  $('campaignCap').min = limit.total_cap_usd;
  $('capContext').textContent = `${money(limit.unreserved_usd)} currently unreserved. Your design plan is retained.`;
  $('capMessage').textContent = '';
  capDialog.showModal();
};
$('campaignCap').oninput = () => { if (capRequest) capRequest.request_id = crypto.randomUUID().replaceAll('-', ''); };
capDialog.addEventListener('close', () => {
  if (capReturnToRun && current?.id === capRequest?.campaign_id) {
    capReturnToRun = false;
    openRunApproval();
  }
});
$('capForm').onsubmit = async e => {
  e.preventDefault();
  const request = {...capRequest, total_cap_usd:Number($('campaignCap').value)};
  const button = e.target.querySelector('button');
  button.disabled = true;
  try {
    if (current?.id !== request.campaign_id) throw new Error('Campaign changed; reopen Edit budget.');
    await api('/api/agents/budget', request);
    await refreshAgents();
    window.renderBudgetCards();
    capDialog.close();
  } catch (err) { $('capMessage').textContent = err.message; }
  finally { button.disabled = false; }
};
document.addEventListener('click', async e => {
  if (e.target.closest('[data-recheck]')) {
    try { await window.refreshReadiness(); }
    catch(err) { notice(err); }
  }
  if (e.target.closest('[data-connections]')) { agentDialog.close(); workspaceView('settings'); }
});
window.renderNavigation();
window.refreshReadiness().catch(notice);
