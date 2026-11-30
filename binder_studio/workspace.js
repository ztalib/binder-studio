/* One campaign workflow. Navigation never submits scientific work. */
const pipelineStages = [
  [
    "Backbones",
    "RFdiffusion",
    "Generate candidate backbone structures aimed at the chosen target patch.",
    "Designed coordinates, linked to the target and hotspot settings.",
  ],
  [
    "Sequences",
    "ProteinMPNN",
    "Design amino-acid sequences for each backbone.",
    "Distinct sequences linked to their parent backbone.",
  ],
  [
    "Folding",
    "Boltz · binder alone",
    "What shape does the binder take on its own, and does it resemble our design?",
    "Each predicted fold, its confidence and its backbone difference from the design. Missing samples remain missing; the worst difference is retained.",
  ],
  [
    "Binding prediction",
    "Boltz · target + binder",
    "How are the target and binder predicted to fit together?",
    "A predicted complex and its scores. Interface confidence describes confidence in the arrangement; it is not measured binding strength.",
  ],
  [
    "Binding-site placement",
    "Hotspot contact calculation",
    "Did the predicted binder land where we wanted?",
    "Distances from the binder to the chosen target residues. This checks the predicted position; it does not move the binder or run another AI prediction.",
  ],
  [
    "Occlusion",
    "Receptor-overlap calculation",
    "Would the positioned binder obstruct the receptor’s space?",
    "Overlap measurements against a declared receptor reference. Used for blocking objectives; this is geometry, not proof of functional inhibition.",
  ],
  [
    "Selectivity",
    "Declared target-panel predictions",
    "How do predictions for intended targets compare with unwanted targets?",
    "A complete intended/off-target comparison under the case’s scoring policy. Prediction scores are not measured specificity.",
  ],
  [
    "Breadth",
    "Declared target-panel predictions",
    "Does the candidate cover all the intended targets or variants?",
    "One result for every required intended target. Compatible predictions can be shared with Selectivity; separating the display does not duplicate jobs.",
  ],
  [
    "AF3",
    "AlphaFold 3 · optional",
    "Does a second prediction method support the complex and its placement?",
    "A reviewed candidate/control panel, with site and applicable occlusion checks repeated. Startup and shutdown remain a joint manual test.",
  ],
];
const liveRoot = $("live");
const resultsSection = $("results").parentElement;
const eventsSection = $("events").parentElement;
const connections = $("connectionForm").closest("details");
const settingsBlocks = document.createElement("div");
settingsBlocks.className = "settings-blocks";
settingsBlocks.innerHTML = `<section id="aiSettings" class="settings-card"><h2>AI adviser</h2><div id="aiModel"></div><div id="aiKeyHome"></div></section><section id="predictionSettings" class="settings-card"><h2>Prediction services</h2><div id="predictionKeys"></div><p id="connectionStatus" role="status"></p></section>`;
// Retain the existing masked inputs and backend route; remove repeated status prose.
$("connectionStatus").remove();
$("connectionHome").append(settingsBlocks);
for (const [name, title, home] of [
  ["OPENAI_API_KEY", "OpenAI", "aiKeyHome"],
  ["NVIDIA_API_KEY", "NVIDIA", "predictionKeys"],
  ["BOLTZ_API_KEY", "Boltz", "predictionKeys"],
]) {
  const input = $(name),
    row = document.createElement("form");
  row.className = "key-row";
  row.innerHTML = `<label for="${name}">${title} key <span id="${name}-state" class="key-state">Not set</span></label><div class="key-controls"><button type="button" class="text-button" data-key-edit="${name}">Update</button><button type="submit" hidden>Save key</button></div><p class="key-message" role="status"></p>`;
  input.placeholder = "Enter a new key";
  input.hidden = true;
  row.querySelector(".key-controls").prepend(input);
  $(home).append(row);
  row.querySelector("[data-key-edit]").onclick = (e) => {
    input.hidden = false;
    row.querySelector('[type="submit"]').hidden = false;
    e.target.hidden = true;
    input.focus();
  };
  row.onsubmit = async (e) => {
    e.preventDefault();
    if (!input.value.trim()) return;
    try {
      await api("/api/connections", { [name]: input.value.trim() });
      input.value = "";
      input.hidden = true;
      row.querySelector('[type="submit"]').hidden = true;
      row.querySelector("[data-key-edit]").hidden = false;
      row.querySelector(".key-message").textContent =
        "Saved for this server session only. Add it to .env to keep it after restart or use it in a notebook.";
      await window.refreshConnectionStatus();
    } catch (err) {
      row.querySelector(".key-message").textContent = err.message;
    }
  };
}
connections.hidden = true;
$("evidenceSection").append(connections); // Original compatibility form is inactive.
window.refreshConnectionStatus = async () => {
  const info = await api("/api/connections");
  for (const [name, set] of Object.entries(info.configured))
    $(name + "-state").textContent = set ? "Set" : "Not set";
};
window.refreshConnectionStatus().catch(notice);
const toolsMenu = document.createElement("details");
toolsMenu.id = "toolsMenu";
toolsMenu.innerHTML =
  '<summary>More</summary><div><button id="loopsTab">Loops</button><button id="pipelineTab">Pipeline</button><button id="roundHistoryLink">Round history</button><button id="referenceHistoryLink">Reference history</button></div>';
for (const id of ["projectTab", "reviewTab", "settingsTab"])
  toolsMenu.lastElementChild.append($(id));
$("campaignTab").textContent = "Back to campaign";
$("campaignTab").hidden = true;
$("campaignTab").parentElement.append(toolsMenu);
const rename = document.createElement("dialog");
rename.id = "campaignMenu";
rename.innerHTML =
  '<form id="renameForm"><h2>Rename loop</h2><label>Loop name<input id="renameName" maxlength="100" required></label><button class="primary">Save name</button><button type="button" data-close-dialog>Cancel</button></form>';
document.body.append(rename);
let renameTarget = null;
const utilityPages = document.createElement("div");
utilityPages.innerHTML = `<div id="loopsView" hidden><div class="bar"><h1>Loops</h1><button id="newLoop" class="primary">New loop</button></div><p class="muted">Your saved binder campaigns.</p><div id="loopsList" class="utility-grid"></div></div><div id="referenceView" hidden><div class="bar"><h1>Reference history</h1><div id="referenceExport"></div></div><p class="utility-scope"></p><p class="muted">Sources imported before design. These steps read saved evidence; they do not generate or predict binders.</p><div id="referenceImports"></div><details id="referenceEvents"><summary>Activity log</summary></details></div><div id="roundsView" hidden><h1>Round history</h1><p class="utility-scope"></p><p class="muted">Design batches and their saved decisions. Open a round to inspect its candidates.</p></div>`;
$("campaignView").parentElement.append(utilityPages);
const pipelinePage = document.createElement("div");
pipelinePage.id = "pipelineView";
pipelinePage.hidden = true;
pipelinePage.innerHTML = `<h1>Pipeline explained</h1><p>Discover → plan → run these checks → review → choose the next round.</p><p class="muted">The case decides which checks are required. This page explains the full workflow; the campaign shows what actually ran.</p><div class="utility-grid">${pipelineStages.map(([name, tool, question, output], i) => `<section><h2>${i + 1} · ${name}</h2><p>${question}</p><p>${output}</p><p class="muted"><strong>Method:</strong> ${tool}</p></section>`).join("")}</div><section><h2>Reading a placement result</h2><p>First choose the desired patch using hotspot residues. Generate candidates aimed at it, then predict the target and binder together. Finally measure contact with those hotspots in the predicted model.</p><p>A case might require a chosen hotspot within 5 Å of the binder. A nearest distance of 9.31 Å would miss that rule, even if the predicted complex has high confidence. This describes predicted placement; it does not establish experimental nonbinding. Each round retains its own exact rule.</p></section>`;
utilityPages.append(pipelinePage);
$("pipelineTab").onclick = () => workspaceView("pipeline");
$("loopsTab").onclick = () => workspaceView("loops");
$("newLoop").onclick = () => {
  workspaceView("campaign");
  setup().catch(notice);
};
async function renderLoops() {
  const [labels, project] = await Promise.all([
    api("/api/campaign-labels"),
    api("/api/project"),
  ]);
  $("loopsList").innerHTML = labels.length
    ? labels
        .map((loop) => {
          const runs = project.runs.filter(
            (r) => r.campaign_id === loop.id && r.kind !== "reference_control",
          );
          const rounds = runs.reduce((n, r) => n + r.round, 0);
          const count = runs
            .flatMap((r) => r.candidates)
            .filter((c) => c.status === "predicted").length;
          return `<section class="loop-card"><p class="eyebrow">${String(loop.number).padStart(3, "0")} · ${escapeText(loop.created_date)}${loop.id === current?.id ? " · Current" : ""}</p><h2>${escapeText(loop.name)}</h2><p class="muted">${rounds ? `${rounds} design rounds · ${count} Boltz predictions` : "No scientific design rounds yet"}</p><div class="actions"><button data-open-loop="${loop.id}">Open loop</button><button class="text-button" data-rename-loop="${loop.id}">Rename</button></div></section>`;
        })
        .join("")
    : "<section><p>No loops saved yet.</p></section>";
}
$("loopsList").onclick = async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  try {
    if (b.dataset.openLoop) {
      await list(b.dataset.openLoop);
      workspaceView("campaign");
    } else if (b.dataset.renameLoop) {
      renameTarget = await api("/api/campaigns/" + b.dataset.renameLoop);
      $("renameName").value = renameTarget.display.name;
      rename.showModal();
      $("renameName").focus();
    }
  } catch (err) {
    notice(err);
  }
};
$("campaignHeading").classList.add("sr-only");
$("campaignView").querySelector(".bar + p").hidden = true;
const shell = document.createElement("div");
shell.className = "workflow-layout";
shell.innerHTML = `<aside class="workflow-rail"><nav id="workflowNav" aria-label="Campaign workflow">
<button data-step="setup">1 · Campaign brief</button><button data-step="discover">2 · Target</button><button data-step="plan">3 · Design plan</button><button data-step="run">4 · Run</button>
<button data-step="review">5 · Results</button><small class="return-loop">↳ Next round → Design plan</small></nav></aside>
<div class="workflow-content"><header class="workflow-heading"><p id="workflowLocation" class="muted"></p><h2 id="workflowTitle"></h2><p id="workflowPurpose"></p></header><p id="campaignStatus" class="campaign-status" role="status"></p>
<details id="stageProgress"><summary>Scientific stages</summary><ol id="innerLoop" aria-label="Scientific stages"></ol></details>
<div id="panel-setup" hidden><section><h3>Campaign objective</h3><p id="savedObjective"></p><div data-readiness></div><button data-step="discover" class="primary">Continue to Target</button></section></div>
<div id="panel-discover" hidden><section id="discoveryIntro"><h3>Target structure</h3><form id="targetImportForm" hidden><p>Import the structure you want to design against. This downloads public coordinates and calculates exposed residues; it makes no paid model calls.</p><label>Target PDB ID<input id="targetPdb" placeholder="For example, 1ABC" maxlength="4" required></label><label>Protein chain<input id="targetChain" placeholder="Leave blank if there is only one protein chain" maxlength="1"></label><p>The first PDB ID in your brief is suggested. Confirm it is your primary target, not a backup or comparison.</p><button class="primary" id="importTarget">Import target structure</button><p id="targetImportStatus" role="status"></p></form><button id="loadEvidence" class="primary">Load case evidence</button><p id="referenceStatus"></p><div id="discoveryChatHome"><button class="primary" data-recommend id="discoverRecommend" hidden>Analyze target</button><button class="text-button" data-discuss>Discuss</button><p id="discoveryDecisionStatus" role="status"></p></div></section><details id="targetEvidence"><summary>Inspect sources</summary><div id="discoveryEvidence"></div></details></div>
<div id="panel-plan" hidden><section id="planPreview"><h3>Prepare an experiment</h3><p>Import a structure in Target to prepare your first design plan.</p><button data-step="discover">Go to Target</button></section><div id="planAllowances"></div><details id="manualPreparation"><summary>Manual preparation</summary></details></div>
<div id="panel-run" hidden><section id="runProgress"></section><details id="runTechnical"><summary>Execution details</summary></details></div>
<div id="panel-review" hidden><section id="campaignSummary"></section><section id="resultBlock"><h2>Runs & candidates</h2><div id="roundSummary"></div><div id="roundKey" class="results-key"></div><div id="visibleCandidates"></div></section><section id="currentRecommendation"></section><section id="controlResults"><h2>Predictor checks</h2><p class="muted">Shared across rounds: test whether Boltz and AF3 reproduce a known binder’s published binding position. These controls help judge predictor reliability.</p><div id="reviewResults"></div></section></div>
<div id="panel-record" hidden><h2>Reference history</h2></div></div>`;
liveRoot.prepend(shell);
const storage = document.createElement("div");
storage.id = "evidenceStorage";
storage.hidden = true;
storage.innerHTML =
  '<section id="af3Status" hidden></section><details id="candidateDetails"><summary>Candidates</summary><div id="roundCandidates"></div></details><details id="roundHistory"><summary>Round history</summary><div id="runHistory"></div></details><section id="analysisEvidence"></section>';
document.body.append(storage);
const evidenceDialog = document.createElement("dialog");
evidenceDialog.id = "evidenceDialog";
evidenceDialog.innerHTML =
  '<div class="dialog-head"><h2 id="evidenceTitle">Evidence</h2><button data-close-dialog aria-label="Close evidence">Close</button></div><div id="evidenceBody"></div>';
document.body.append(evidenceDialog);
evidenceDialog.addEventListener("close", () => {
  for (const child of [...$("evidenceBody").children]) {
    const home =
      child.id === "controlPanel"
        ? $("discoveryEvidence")
        : $("evidenceStorage");
    home.append(child);
  }
});
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-close-dialog]"))
    e.target.closest("dialog").close();
});
function openEvidence(kind, key) {
  for (const child of [...$("evidenceBody").children]) {
    const home =
      child.id === "controlPanel"
        ? $("discoveryEvidence")
        : $("evidenceStorage");
    home.append(child);
  }
  const ids = {
    design: "candidateDetails",
    controls: "controlPanel",
    af3: "af3Status",
    history: "roundHistory",
    analysis: "analysisEvidence",
  };
  const node = $(ids[kind]);
  if (!node) return;
  if (kind === "design") renderRoundSelection(key);
  node.hidden = false;
  if (node.tagName === "DETAILS") node.open = true;
  $("evidenceTitle").textContent = {
    design: "Candidates",
    controls: "Controls",
    af3: "AF3 result",
    history: "Round history",
    analysis: "Saved-file analysis",
  }[kind];
  $("evidenceBody").append(node);
  if (!evidenceDialog.open) evidenceDialog.showModal();
}
$("roundHistoryLink").onclick = () => workspaceView("rounds");
$("roundsView").append($("runHistory"));
$("manualPreparation").append($("preparationSection"), $("liveStart"));
$("runTechnical").append($("scienceSection"));
$("discoveryEvidence").append(
  $("caseContext"),
  $("structureSection"),
  $("evidenceSection"),
);
$("panel-record").append($("referenceStage"), $("adviceSection"));
$("referenceImports").append(resultsSection);
const importOne = document.querySelector('[data-action="one"]');
importOne.textContent = "Import next source step";
resultsSection.append(importOne);
resultsSection.querySelector("h2").textContent = "Source imports";
$("referenceExport").append($("export"));
$("referenceEvents").append($("events"));
eventsSection.hidden = true;
$("export").textContent = "Export reference record";
const controlPanel = document.createElement("section");
controlPanel.id = "controlPanel";
$("discoveryEvidence").prepend(controlPanel);
let controlOptions = null;
async function renderControl(state, runs) {
  if (!controlOptions) controlOptions = await api("/api/control-protocols");
  if (current?.id !== state.id) return;
  const control = runs.find(
    (r) =>
      r.kind === "reference_control" &&
      r.protocol?.kind !== "variant_diagnostic",
  );
  const protocol = controlOptions.find((p) =>
    state.case.assets?.some((a) => a.sha256 === p.protocol.asset_sha256),
  );
  if (!protocol && !control) {
    controlPanel.hidden = true;
    return;
  }
  controlPanel.hidden = false;
  const p = control?.protocol || protocol.protocol;
  const parent = runs.find(
    (r) => r.kind !== "reference_control" && r.status === "completed",
  );
  const header = `<p class="eyebrow">Known-binder calibration</p><h2>${escapeText(p.title)}</h2>`;
  if (control?.protocol?.kind === "matched_science") {
    const c = control.candidates[0], spec = control.science_spec.spec;
    const comparisons = c.reference_comparisons || [];
    controlPanel.innerHTML = header + `<p>Same prediction settings as the linked design round. Known binder; no new design.</p><p class="verdict">${escapeText(control.verdict || control.status)}</p><p>${escapeText(control.reason)}</p><div class="table-scroll"><table class="matched-control-samples"><thead><tr><th>Sample</th><th>Binder-alone RMSD</th><th>Complex ipTM</th><th>Reference-pose DockQ</th></tr></thead><tbody>${Array.from({length: Math.max(spec.fold.samples, spec.complex.samples)}, (_, i) => {
      const n = i + 1, fold = c.folding?.samples?.find(s => s.sample === n), complex = c.complex?.samples?.find(s => s.sample === n), comparison = comparisons.find(s => s.sample === n);
      return `<tr><th>${n}</th><td>${fold?.ca_rmsd_angstrom?.toFixed(3) ?? "Pending"}</td><td>${complex?.confidence?.iptm?.toFixed(3) ?? "Pending"}</td><td>${comparison?.dockq?.toFixed(3) ?? "Pending"}</td></tr>`;
    }).join("")}</tbody></table></div><p>Median DockQ: ${control.median_dockq?.toFixed(3) ?? "Pending"} · case criterion ≥ ${p.median_dockq_min}. Folding compares with the binder’s deposited bound shape.</p><p>${(c.complex?.samples || []).filter(s => s.execution === "complete").map(s => `<button data-protein-run="${control.id}" data-protein-candidate="${c.id}" data-protein-sample="${s.sample}">View sample ${s.sample}</button>`).join(" ")}</p><details><summary>Protocol and evidence</summary><p>${escapeText(p.interpretation)}</p><p>Target chain ${escapeText(spec.components[0].chain)} · binder chain ${escapeText(spec.binder_chain)}.</p><a href="/api/scientific-file/${control.id}/${c.id}/request.json" target="_blank">Complex request</a> · <a href="/api/scientific-file/${control.id}/${c.id}-fold/request.json" target="_blank">Folding request</a> · <a href="/api/scientific-file/${control.id}/reference/designed-complex.pdb" target="_blank">Deposited reference</a></details>${control.status === "blocked" ? `<button data-control-resume="${control.id}">Resume saved control</button>` : ""}${control.status === "running" ? `<button data-control-stop="${control.id}">Stop further control submissions</button>` : ""}`;
  } else if (control) {
    controlPanel.innerHTML =
      header +
      `<p>Does the predictor place this known binder in its experimentally observed position on the target?</p><p class="verdict">${escapeText(control.verdict === "Reference pose recovered" ? "Yes — matches the measured structure" : control.verdict ? "No — misses the measured structure" : control.status)}</p><p>${escapeText(control.reason)}</p><table><thead><tr><th>Seed</th><th>Status</th><th>DockQ</th><th>ipTM</th><th>Evidence</th></tr></thead><tbody>${control.candidates.map((c) => `<tr><td>${c.seed}</td><td>${escapeText(c.status === "predicted" ? "Scored" : (control.jobs.find((j) => j.id === c.id)?.status || c.status).replaceAll("_", " "))}</td><td>${c.measurements?.dockq?.toFixed(3) ?? "Not scored"}</td><td>${c.confidence?.iptm?.toFixed(3) ?? "—"}</td><td>${c.status === "predicted" ? `<button data-protein-run="${control.id}" data-protein-candidate="${c.id}">View protein</button> · <a href="/api/scientific-file/${control.id}/${c.id}/predicted.cif" target="_blank">Structure</a> · <a href="/api/scientific-file/${control.id}/${c.id}/request.json" target="_blank">Inputs</a> · <a href="/api/scientific-file/${control.id}/${c.id}/response.json" target="_blank">Receipt</a>` : "Pending"}</td></tr>`).join("")}</tbody></table><p>Median DockQ: <strong>${control.median_dockq?.toFixed(3) ?? "Awaiting all three samples"}</strong> · criterion ≥ ${p.median_dockq_min}</p><p class="muted">$${control.reserved_usd.toFixed(2)} cumulative reservation includes $${control.prior_reserved_usd.toFixed(2)} from the design pilot.</p><details><summary>Frozen protocol and mapping</summary><p>${escapeText(p.interpretation)}</p><p>Resolved target: ${p.target.residues} residues (${p.target.chain}:${p.target.first}–${p.target.last}); reference: ${p.reference.residues} residues (${p.reference.chain}:${p.reference.first}–${p.reference.last}). Request/scoring chains: target B, reference A.</p><a href="/api/scientific-file/${control.id}/reference/designed-complex.pdb" target="_blank">Scoring reference coordinates</a></details>${control.status === "blocked" ? `<button data-control-resume="${control.id}">Resume saved control</button>` : ""}${control.status === "running" ? `<button data-control-stop="${control.id}">Stop further control submissions</button>` : ""}`;
  } else {
    controlPanel.innerHTML =
      header +
      `<p>Predict the resolved known pair without a bound-interface template or contact restraint. Score each result against the deposited complex.</p><p>Seeds: ${p.seeds.join(", ")} · 3 sequential requests · median DockQ ≥ ${p.median_dockq_min}</p><p>${p.target.residues} target residues + ${p.reference.residues} reference residues. No new backbone generation or AF3.</p><p class="muted">${escapeText(p.interpretation)}</p>${parent ? `<p>$${parent.reserved_usd.toFixed(2)} already reserved of $${parent.limits.max_cost_usd.toFixed(2)}. The control keeps those reservations and the original deadline, with at most 30 additional minutes.</p><button class="primary" data-control-start="${parent.id}" data-protocol="${protocol.id}" data-revision="${protocol.revision}">Run known-binder control</button>` : '<p class="muted">Complete and review a design pilot before continuing its allowance into this control.</p>'}`;
  }
  const diagnostic = runs.find(
    (r) => r.protocol?.kind === "variant_diagnostic",
  );
  if (diagnostic)
    controlPanel.innerHTML += `<details><summary>Changed-binder comparisons · ${escapeText(diagnostic.status)}</summary><p>${escapeText(diagnostic.protocol.interpretation)}</p><div class="table-scroll"><table><thead><tr><th>Variant</th><th>ipTM</th><th>Similarity to original structure</th><th>Evidence</th></tr></thead><tbody>${diagnostic.candidates.map((c) => `<tr><td>${escapeText(c.label)} · seed ${c.seed}</td><td>${c.confidence?.iptm?.toFixed(3) ?? "Pending"}</td><td>${c.measurements?.reference_pose_similarity_dockq?.toFixed(3) ?? "Pending"}</td><td>${c.status === "predicted" ? `<button data-protein-run="${diagnostic.id}" data-protein-candidate="${c.id}">View protein</button>` : escapeText(c.status)}</td></tr>`).join("")}</tbody></table></div><p>${escapeText(diagnostic.reason)}</p><p class="muted">These variants have weaker binding in published experiments. A similar predicted position does not mean similar binding strength; these structure comparisons cannot rank their affinity.</p></details>`;
}
controlPanel.onclick = async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  try {
    if (b.dataset.controlStart)
      await api("/api/control/start", {
        parent_run_id: b.dataset.controlStart,
        protocol_id: b.dataset.protocol,
        protocol_revision: b.dataset.revision,
      });
    else if (b.dataset.controlResume)
      await api("/api/live/resume", { id: b.dataset.controlResume });
    else if (b.dataset.controlStop)
      await api("/api/live/stop", { id: b.dataset.controlStop });
    else return;
    await refreshScience();
  } catch (error) {
    notice(error);
  }
};
let workflowStep = "review",
  workspaceCampaign = "",
  scientificRuns = [],
  designRounds = [],
  workspaceSerial = "";
function showPanel(name) {
  const aliases = {
    summary: "review",
    candidates: "review",
    controls: "discover",
    prepare: "plan",
    agents: "review",
  };
  workflowStep = aliases[name] || name;
  for (const step of ["setup", "discover", "plan", "run", "review", "record"])
    $("panel-" + step).hidden = step !== workflowStep;
  document
    .querySelectorAll("#workflowNav button")
    .forEach((b) =>
      b.setAttribute("aria-current", String(b.dataset.step === workflowStep)),
    );
  $("stageProgress").hidden = !["run", "review"].includes(workflowStep);
  $("stageProgress").open = workflowStep === "run";
  window.renderNavigation?.();
  window.positionAgent?.();
  if (name === "candidates") openEvidence("design");
  $("campaignStatus").hidden = workflowStep === "review";
}
liveRoot.addEventListener("click", (e) => {
  const b = e.target.closest("[data-step]");
  if (b) showPanel(b.dataset.step);
});
$("referenceHistoryLink").onclick = () => workspaceView("reference");
function workspaceView(name) {
  for (const [id, tab, view] of [
    ["campaignView", "campaignTab", "campaign"],
    ["reviewView", "reviewTab", "review"],
    ["projectView", "projectTab", "project"],
    ["connectionView", "settingsTab", "settings"],
    ["loopsView", "loopsTab", "loops"],
    ["pipelineView", "pipelineTab", "pipeline"],
    ["referenceView", "referenceHistoryLink", "reference"],
    ["roundsView", "roundHistoryLink", "rounds"],
  ]) {
    $(id).hidden = view !== name;
    $(tab).setAttribute("aria-current", String(view === name));
  }
  $("toolsMenu").open = false;
  $("campaignTab").hidden = name === "campaign";
  if (name === "review") refresh().catch(notice);
  if (name === "project") refreshProject().catch(notice);
  if (name === "loops") renderLoops().catch(notice);
  document
    .querySelectorAll(".utility-scope")
    .forEach(
      (el) =>
        (el.textContent =
          current?.display?.label || "Select a loop to see its history."),
    );
}
switchTab = (review) => workspaceView(review ? "review" : "campaign");
$("projectTab").onclick = () => workspaceView("project");
$("settingsTab").onclick = () => workspaceView("settings");
$("renameForm").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const s = await api("/api/campaigns/rename", {
      id: renameTarget.id,
      version: renameTarget.version,
      name: $("renameName").value,
    });
    await list(selected || s.id);
    $("campaignMenu").close();
    await renderLoops();
  } catch (e) {
    notice(e);
  }
};
let targetFormCampaign = "";
$("targetImportForm").onsubmit = async (event) => {
  event.preventDefault();
  $("importTarget").disabled = true;
  $("targetImportStatus").textContent = "Downloading coordinates and calculating exposed residues…";
  try {
    show(await api("/api/target/import", {id:current.id, version:current.version, accession:$("targetPdb").value, chain:$("targetChain").value}));
    $("notice").textContent = "";
  } catch (err) { $("targetImportStatus").textContent = err.message; }
  finally { $("importTarget").disabled = false; }
};
$("loadEvidence").onclick = async () => {
  try {
    show(
      await api("/api/command", {
        id: current.id,
        version: current.version,
        action: "bounded",
      }),
    );
  } catch (e) {
    notice(e);
  }
};
function roundList(runs) {
  let n = 0;
  return [...runs]
    .reverse()
    .filter((r) => r.kind !== "reference_control")
    .flatMap((r) =>
      Array.from({ length: r.round }, (_, i) => ({
        number: ++n,
        run: r,
        local: i + 1,
        key: r.id + ":" + (i + 1),
        candidates: r.candidates.filter((c) => c.round === i + 1),
      })),
    );
}
const score = (x) =>
  x == null
    ? "—"
    : x !== 0 && Math.abs(x) < 0.001
      ? x.toExponential(2)
      : x.toFixed(3);
function contactInspection(run, candidate) {
  return window.agentState?.campaign_id === current?.id
    ? window.agentState.candidate_inspections?.[run.id + ":" + candidate.id]
    : null;
}
function nearestHotspot(run, candidate) {
  if (run.science_spec) {
    const values = (candidate.complex?.samples || []).flatMap(s => (s.hotspot_distances || []).map(d => d.distance_angstrom));
    return values.length ? Math.min(...values) : null;
  }
  const inspection = contactInspection(run, candidate);
  const values = Object.values(
    inspection?.available
      ? inspection.hotspot_distances_angstrom
      : candidate.measurements?.hotspot_distances_angstrom || {},
  );
  return values.length ? Math.min(...values) : null;
}
function metricRange(values, digits = 2) {
  const numbers = values.filter((x) => Number.isFinite(x));
  if (!numbers.length) return "—";
  const low = Math.min(...numbers),
    high = Math.max(...numbers);
  return low === high
    ? low.toFixed(digits)
    : `${low.toFixed(digits)}–${high.toFixed(digits)}`;
}
function roundGeometry(row) {
  const round = designRounds.find((r) => r.key === row.key);
  if (!round) return "—";
  const candidates = round.candidates.filter((c) => c.status === "predicted");
  if (round.run.science_spec) {
    const samples = candidates.flatMap(c => c.complex?.samples || []);
    return `<span>Fold RMSD: ${metricRange(samples.map(s => s.binder_backbone_rmsd_angstrom))} Å</span><span>Site distance: ${metricRange(samples.flatMap(s => (s.hotspot_distances || []).map(d => d.distance_angstrom)))} Å</span><span>Hits: ${metricRange(samples.map(s => s.hotspot_hits), 0)} / ${row.hotspots.length}</span><small>All complex samples</small>`;
  }
  return `<span>Fold RMSD: ${metricRange(candidates.map((c) => c.measurements?.binder_backbone_rmsd_angstrom))} Å</span><span>Site distance: ${metricRange(candidates.map((c) => nearestHotspot(round.run, c)))} Å</span><span>Hits: ${metricRange(
    candidates.map((c) => c.measurements?.hotspot_hits?.length),
    0,
  )} / ${row.hotspots.length}</span>`;
}
function foldCell(candidate) {
  const fold = candidate.folding;
  if (!fold) return "Not run";
  const value =
    fold.status === "complete"
      ? fold.worst_rmsd_angstrom.toFixed(2)
      : "Needs evidence";
  return `${value}<small>${fold.completed_samples} / ${fold.expected_samples} samples</small><details><summary>Fold samples</summary>${fold.samples.map((s) => `<p>Sample ${s.sample}: ${s.status === "complete" ? `${s.ca_rmsd_angstrom.toFixed(2)} Å · confidence ${score(s.complex_plddt)}` : escapeText(s.reason)}</p>`).join("")}</details>`;
}
function candidateTable(round, heading = true) {
  if (!round) return "<p>No design candidates yet.</p>";
  const r = round.run;
  if (r.science_spec) return scientificCandidateTable(round, heading);
  return `${heading ? `<h3>Round ${round.number} · ${round.candidates.length} candidates</h3>` : ""}<div class="table-scroll"><table class="candidate-scores"><thead><tr><th>Candidate / sequence</th><th>Boltz binding score ↑</th><th>Boltz ipTM ↑</th><th>Folding<small>worst RMSD (Å) ↓</small></th><th>Fold in complex<small>RMSD (Å) ↓</small></th><th>Intended-site contact<small>nearest hotspot (Å) ↓</small></th><th>Hotspots hit</th><th>Result</th></tr></thead><tbody>${round.candidates
    .map((c, i) => {
      const inspection = contactInspection(r, c),
        nearest = nearestHotspot(r, c);
      const distances = inspection?.available
        ? inspection.hotspot_distances_angstrom
        : c.measurements?.hotspot_distances_angstrom;
      return `<tr><td><strong>Candidate ${i + 1}</strong><small>${escapeText(c.backbone)}</small><details><summary>Sequence · ${c.sequence?.length || "?"} aa</summary><code class="sequence">${escapeText(c.sequence || "Unavailable")}</code></details>${c.status === "predicted" ? `<button class="text-button" data-protein-run="${r.id}" data-protein-candidate="${c.id}" data-protein-title="Round ${round.number} · Candidate ${i + 1}">View protein</button>` : ""}</td><td>${score(c.binding_metrics?.binding_confidence)}</td><td>${score(c.confidence?.iptm)}</td><td>${foldCell(c)}</td><td>${c.measurements?.binder_backbone_rmsd_angstrom?.toFixed(2) ?? "—"}</td><td>${nearest?.toFixed(2) ?? "—"}${
        distances
          ? `<details><summary>Each hotspot</summary>${Object.entries(distances)
              .map(
                ([site, d]) =>
                  `<small>${escapeText(r.settings.chain)}:${escapeText(site)} · ${d.toFixed(2)} Å</small>`,
              )
              .join("")}</details>`
          : "<small>Coordinates unavailable</small>"
      }</td><td>${c.measurements ? `${c.measurements.hotspot_hits.length} / ${r.settings.hotspots.length}` : "—"}</td><td>${c.assessment === "passes exploratory checks" ? "Passes screen" : c.assessment ? "Does not pass" : escapeText(c.status)}</td></tr>`;
    })
    .join(
      "",
    )}</tbody></table></div><dl class="score-key"><div><dt>Binding score ↑</dt><dd>Boltz’s predicted likelihood of binding. Low is discouraging; high is worth investigating. It does not measure binding strength (Kd).</dd></div><div><dt>ipTM ↑</dt><dd>Confidence in how target and binder fit together (0–1). High confidence can still put the binder on the wrong site.</dd></div><div><dt>Fold agreement · RMSD ↓</dt><dd>Designed versus predicted binder backbone after aligning the binder itself (Cα RMSD; lower is closer). This uses the binder within the complex prediction. Independent binder-alone folding has not been checked.</dd></div><div><dt>Intended-site contact · distance ↓</dt><dd>Nearest non-hydrogen atom pair between binder and a selected target hotspot, calculated from the saved Boltz model. A hotspot is hit within ${r.policy?.contact_angstrom ?? "the saved cutoff of"} Å. This cutoff was fixed in the run’s screening rules before prediction.</dd></div></dl>`;
}
function scientificCandidateTable(round, heading = true) {
  const report = window.agentState?.stage_reports?.[round.key];
  if (!report) return "<p>Loading saved stage results…</p>";
  const r = round.run;
  return `${heading ? `<h3>Round ${round.number} · ${round.candidates.length} candidates</h3>` : ""}<p class="muted">Each cell is a saved stage decision. Measured means a result exists; it does not mean the candidate passed a selection rule.</p><div class="table-scroll"><table class="stage-matrix"><thead><tr><th>Candidate</th>${report.stages.map(s => `<th>${escapeText(s.name)}<small>${s.optional ? "Optional" : s.not_applicable === s.candidates && s.candidates ? "Not applicable" : `${s.measured} / ${s.candidates} complete${s.rejected ? ` · ${s.rejected} rejected` : ""}`}</small></th>`).join("")}<th>Outcome</th></tr></thead><tbody>${report.candidates.map((row, i) => {
    const c = round.candidates.find(c => c.id === row.id);
    return `<tr><th scope="row"><a href="#${r.id}-${c.id}-evidence">Candidate ${i + 1}</a><small>${escapeText(c.backbone)}</small></th>${row.stages.map(s => `<td class="stage-${s.decision}"><span title="${escapeText(s.reason)}">${escapeText(s.label)}</span>${s.stage === "folding" && c.folding?.status === "complete" ? `<small>${c.folding.worst_rmsd_angstrom.toFixed(2)} Å worst</small>` : ""}${["selectivity", "breadth"].includes(s.stage) && s.measurements.value != null ? `<small>${s.measurements.value.toFixed(2)} Å</small>` : ""}</td>`).join("")}<td>${row.decision === "reject" ? "Rejected" : row.selection?.selected ? "Computational shortlist" : row.selection?.rank ? `Rank ${row.selection.rank}` : row.decision === "hold" ? "Needs evidence / decision" : "Complete"}${row.selection?.selected ? `<small>Rank ${row.selection.rank}</small>` : ""}</td></tr>`;
  }).join("")}</tbody></table></div>${report.candidates.map((row, i) => {
    const c = round.candidates.find(c => c.id === row.id), samples = c.complex?.samples || [];
    return `<details class="candidate-evidence" id="${r.id}-${c.id}-evidence"><summary>Candidate ${i + 1} · evidence & structures</summary><p>${escapeText(row.reason)}</p><p class="muted">${escapeText(c.complex?.evidence_type || row.evidence_type)} · ${escapeText(c.id)}</p><p><strong>Sequence · ${c.sequence.length} aa</strong><br><code class="sequence">${escapeText(c.sequence)}</code></p><h4>Folding · binder alone</h4>${foldCell(c)}<h4>Binding prediction · target + binder</h4><div class="table-scroll"><table><thead><tr><th>Sample</th><th>ipTM</th><th>Binder shape RMSD (Å)</th><th>Hotspots hit</th><th>Nearest chosen hotspot (Å)</th><th>Evidence</th></tr></thead><tbody>${samples.map(s => {
      const distances = (s.hotspot_distances || []).map(x => x.distance_angstrom).filter(x => typeof x === "number");
      return `<tr><td>${s.sample}</td><td>${score(s.confidence?.iptm)}</td><td>${s.binder_backbone_rmsd_angstrom?.toFixed(2) ?? "—"}</td><td>${s.hotspot_hits ?? "—"}</td><td>${distances.length ? Math.min(...distances).toFixed(2) : "—"}</td><td>${s.execution === "complete" ? `<button class="text-button" data-protein-run="${r.id}" data-protein-candidate="${c.id}" data-protein-sample="${s.sample}" data-protein-title="Round ${round.number} · Candidate ${i + 1} · sample ${s.sample}">View protein</button> · <a target="_blank" href="/api/scientific-file/${r.id}/${c.id}/sample-${s.sample}.cif">Coordinates</a>` : escapeText(s.reason || s.execution)}</td></tr>`;
    }).join("")}</tbody></table></div><dl class="stage-reasons">${row.stages.filter(s => !["backbones", "sequences", "folding", "complex"].includes(s.stage)).map(s => `<div><dt>${escapeText(s.name)}</dt><dd>${escapeText(s.reason)}</dd></div>`).join("")}</dl>${c.occlusion ? `<details><summary>Receptor comparisons</summary><pre>${escapeText(JSON.stringify(c.occlusion, null, 2))}</pre></details>` : ""}${c.screens ? `<h4>Target panel</h4><table><thead><tr><th>Target</th><th>Region-to-binder PAE (Å)</th></tr></thead><tbody>${Object.entries(c.screens).map(([target, s]) => `<tr><td>${escapeText(target)}</td><td>${s.value?.toFixed(2) ?? "Needs evidence"}</td></tr>`).join("")}</tbody></table>` : ""}</details>`;
  }).join("")}<details><summary>What these measurements mean</summary><p>Folding compares each binder-alone prediction with its designed backbone. Smaller RMSD means a closer shape. ${r.science_spec.spec.fold_screen?.role === "gate" ? `This case requires every sample to have RMSD ≤ ${r.science_spec.spec.fold_screen.rmsd_max_angstrom} Å; rejected candidates skip later predictions.` : "This case has no folding pass/fail cutoff."}</p><p>ipTM describes confidence in the target–binder arrangement. Hotspot distances describe where the binder landed. Neither measures binding strength.</p><p>Occlusion measures overlap with a declared receptor reference. Selectivity and breadth compare the declared target panel. Missing or inapplicable checks cannot count as passes.</p></details>`;
}
function renderRoundSummary() {
  const rows =
    window.agentState?.campaign_id === current?.id
      ? window.agentState.rounds || []
      : [];
  const name =
    current?.case.metadata?.roles?.find(
      (r) => r.role.toLowerCase() === "target",
    )?.name || "Target";
  $("roundSummary").innerHTML = rows.length
    ? `<div class="table-scroll"><table class="round-summary"><colgroup><col class="round-col"><col class="target-col"><col class="backbone-col"><col class="sequence-col"><col class="prediction-col"><col class="pass-col"><col class="confidence-col"><col class="geometry-col"><col class="settings-col"></colgroup><thead><tr><th>Round</th><th>Target / hotspots</th><th>Backbones<small>made / attempted</small></th><th>Sequences<small>per backbone</small></th><th>Boltz predictions<small>done / total</small></th><th>Selection</th><th>Best Boltz ipTM</th><th>Fold & intended site<small>range across candidates</small></th><th>Settings</th></tr></thead><tbody>${[
        ...rows,
      ]
        .reverse()
        .map(
          (r) =>
            `<tr class="${r.latest ? "latest-round" : ""}"><td><button class="text-button" data-select-round="${r.key}" aria-pressed="${$("roundCandidates").dataset.round === r.key}">Round ${r.number}${r.latest ? "<small>latest</small>" : ""}</button></td><td>${escapeText(name)} · ${escapeText(r.target)}<small>Hotspots ${r.hotspots.map(escapeText).join(", ")}</small></td><td>${r.backbones_completed} / ${r.backbone_attempts}</td><td>${r.sequences_per_backbone}</td><td>${r.predicted} / ${r.candidates}</td><td>${r.scientific ? `${r.shortlisted || 0} shortlisted · ${r.rejected} rejected${r.held ? ` · ${r.held} pending` : ""}` : r.passed}</td><td>${score(r.best_iptm)}</td><td class="geometry-values">${roundGeometry(r)}</td><td><small>Base seed ${r.seed}<br>Temperature ${r.sampling_temperature}</small></td></tr>`,
        )
        .join("")}</tbody></table></div>`
    : `<p>${window.agentState?.campaign_id === current?.id ? "No design rounds yet." : "Loading round history…"}</p>`;
}
$("roundSummary").onclick = (e) => {
  const b = e.target.closest("[data-select-round]");
  if (b) {
    renderRoundSelection(b.dataset.selectRound, true);
    renderRoundSummary();
  }
};
function renderActivity() {
  if (!current || !$("overallActivity")) return;
  const a =
    window.agentState?.campaign_id === current.id ? window.agentState : null;
  const last = a?.messages.at(-1),
    local = window.agentActivityState?.();
  let label = designRounds.length ? "Ready for review" : Object.keys(current?.evidence || {}).length ? "Target ready · prepare a design plan" : "Import target structure to continue";
  if ($("af3Status").dataset.active === "true") label = "AF3 running";
  else if (scientificRuns.some((r) => r.status === "running"))
    label = "Generating / predicting";
  else if (local?.busy || ["analyzing", "reserved"].includes(last?.status))
    label =
      "Agent · " +
      (["analyzing", "reserved"].includes(last?.status)
        ? last.phase_label || "Reviewing results"
        : "Reviewing results");
  else if (last?.status === "blocked") label = "Agent review needs attention";
  else if (a?.decision_current && a?.decision_options?.run_design?.id)
    label = "Plan ready · inspect it in Design plan";
  else if (current.status === "running") label = "Loading source evidence";
  $("overallActivity").textContent = label;
  $("campaignStatus").textContent = label;
}
window.renderActivity = renderActivity;
function renderRoundSelection(key, expand = false) {
  const r = designRounds.find((r) => r.key === key) || designRounds.at(-1);
  const wasOpen =
    $("roundCandidates").dataset.round === r?.key &&
    $("candidateDisclosure")?.open;
  $("roundCandidates").innerHTML = candidateTable(r);
  $("roundCandidates").dataset.round = r?.key || "";
  if (!r) {
    $("visibleCandidates").innerHTML = "";
    $("roundKey").innerHTML = "";
    return;
  }
  const predicted = r.candidates.filter((c) => c.status === "predicted").length;
  const total = designRounds
    .flatMap((x) => x.candidates)
    .filter((c) => c.status === "predicted").length;
  const p = r.run.policy;
  $("visibleCandidates").innerHTML =
    `<details id="candidateDisclosure" ${expand || wasOpen ? "open" : ""}><summary>Round ${r.number} · ${r.candidates.length} candidates${r.number === designRounds.length ? " · latest" : ""}</summary><p class="muted">${predicted} Boltz predictions in this round · ${total} across the campaign.</p>${candidateTable(r, false)}</details>`;
  $("roundKey").innerHTML =
    `<p><strong>For a candidate to pass it should have:</strong></p>${p ? `<ol><li>Fold agreement: backbone RMSD ≤ ${p.backbone_rmsd_max} Å.</li><li>Intended-site contact: at least ${p.minimum_hotspot_hits} chosen hotspot within ${p.contact_angstrom} Å of the binder.</li><li>Boltz ipTM ≥ ${p.iptm_min}.</li></ol>` : "<p>All of that run’s saved computational criteria.</p>"}<p>Rules shown for round ${r.number}. Fold agreement uses the complex prediction. ${r.candidates.filter((c) => c.folding?.status === "complete").length} of ${r.candidates.length} candidates have a complete independent folding check. A pass qualifies for further testing.</p><details><summary>What the measurements mean</summary><p><strong>Fold agreement:</strong> backbone difference between designed and predicted binder after aligning the binder itself. It measures shape, not binding position.</p><p><strong>Intended-site contact:</strong> nearest non-hydrogen atom pair between binder and chosen target residue. The ${p?.contact_angstrom ?? "saved"} Å cutoff is a pipeline screening rule saved before this run; the actual distances come from the predicted coordinates.</p><p><strong>ipTM:</strong> confidence in the predicted target–binder arrangement (0–1). It does not establish binding strength or correct-site placement.</p><p>The table shows each round’s best ipTM and the range of shape/site measurements. Those values can belong to different candidates. Open the round below to see them together for each candidate.</p></details>`;
  if (r.run.science_spec) {
    const spec = r.run.science_spec.spec;
    $("roundKey").innerHTML = `<p><strong>Round ${r.number} · complete-loop protocol</strong></p><p>${spec.fold.samples} folding samples and ${spec.complex.samples} complex samples per candidate. ${spec.site.role === "diagnostic" ? "Site measurements are diagnostic; they do not select a winner." : "Every complex sample must meet the saved placement rules."}</p><p>${spec.selection.authority ? `Selection scope: ${escapeText(spec.selection.authority.replaceAll("_", " "))}.` : "Selection policy has not been approved. These results cannot nominate a wet-lab candidate."}</p>`;
    $("visibleCandidates").innerHTML = scientificCandidateTable(r);
  }
}
$("runHistory").onclick = (e) => {
  const b = e.target.closest("[data-round]");
  if (b) {
    renderRoundSelection(b.dataset.round);
    openEvidence("design", b.dataset.round);
  }
};
window.renderWorkspace = (state, runs) => {
  scientificRuns = runs;
  designRounds = roundList(runs);
  window.scientificRuns = runs;
  if (!state) return;
  if (workspaceCampaign !== state.id) {
    workspaceCampaign = state.id;
    workspaceSerial = "";
    $("roundCandidates").dataset.round = "";
    $("af3Status").hidden = true;
    $("af3Status").dataset.active = "false";
    refreshAf3().catch(notice);
    showPanel(
      runs[0]?.status === "running"
        ? "run"
        : runs.length
          ? "review"
          : "discover",
    );
  }
  document
    .querySelectorAll(".utility-scope")
    .forEach((el) => (el.textContent = state.display?.label || ""));
  const agent =
    window.agentState?.campaign_id === state.id ? window.agentState : null;
  const serial = JSON.stringify([
    state.version,
    runs,
    agent?.reserved_usd,
    agent?.rounds,
    agent?.candidate_inspections,
    agent?.stage_reports,
  ]);
  renderActivity();
  window.renderNavigation?.();
  if (serial === workspaceSerial) return;
  workspaceSerial = serial;
  const latest = designRounds.at(-1),
    run = runs[0],
    control = runs.find(
      (r) =>
        r.kind === "reference_control" &&
        r.protocol?.kind !== "variant_diagnostic",
    );
  const predictions = designRounds
    .flatMap((r) => r.candidates)
    .filter((c) => c.status === "predicted");
  const nowRunning = runs.some((r) => r.status === "running");
  $("campaignStatus").textContent = nowRunning
    ? "Running · follow progress in Run"
    : latest
      ? `Round ${latest.number} finished · review the results before the next design batch`
      : "Nothing running · review the objective and source evidence";
  if (run?.status === "blocked")
    $("campaignStatus").textContent =
      "Needs attention · open Run for the affected job and recovery";
  if ($("af3Status").dataset.active === "true")
    $("campaignStatus").textContent = $("af3Status").dataset.status;
  $("savedObjective").textContent = state.case.objective;
  const newTarget = state.case.metadata?.workflow === "new_target";
  const hasTarget = Object.keys(state.evidence || {}).length > 0;
  $("targetImportForm").hidden = !newTarget || hasTarget;
  if (targetFormCampaign !== state.id) {
    $("targetPdb").value = (state.case.objective.match(/\b[0-9][A-Za-z0-9]{3}\b/) || [""])[0].toUpperCase();
    $("targetChain").value = "";
    targetFormCampaign = state.id;
  }
  $("referenceStatus").textContent = newTarget && !hasTarget ? "Import your target to continue." : state.completed.length
    ? `${Object.keys(state.evidence || {}).length} source${Object.keys(state.evidence || {}).length === 1 ? "" : "s"} loaded.`
    : "Begin with the case’s saved sources.";
  $("discoverRecommend").hidden = !hasTarget;
  $("loadEvidence").hidden = newTarget || !!state.completed.length;
  $("loadEvidence").disabled = state.status === "running";
  $("campaignSummary").innerHTML =
    `<p class="eyebrow">Status</p><h2>${latest ? `Round ${latest.number} · ${nowRunning ? "Running" : "Results ready"}` : "Ready to begin"}</h2><div class="status-counts"><span><strong>${latest?.candidates.filter((c) => c.status === "predicted").length || 0}</strong> predictions this round <small>· ${predictions.length} total</small></span><span id="overallActivity" role="status"></span></div>`;
  renderReviewResults();
  const inspected = $("roundCandidates").dataset.round;
  renderRoundSelection(
    designRounds.some((r) => r.key === inspected) ? inspected : latest?.key,
  );
  renderRoundSummary();
  $("runHistory").innerHTML = designRounds.length
    ? [...designRounds]
        .reverse()
        .map(
          (r) =>
            `<article><button data-round="${r.key}">Round ${r.number} · ${r.candidates.length} candidates${r.run.science_spec ? " · stage decisions saved" : ` · ${r.candidates.filter((c) => c.assessment === "passes exploratory checks").length} pass original screen`}</button><p>${r.run.agent_proposal_id ? "Accepted agent plan" : r.local > 1 ? "Accepted follow-up" : "Initial plan"} · hotspots ${r.run.settings.hotspots.map(escapeText).join(", ")}</p><details><summary>Saved decision and execution identity</summary><p>${escapeText(r.run.reason)}</p>${r.run.recommendations
              .filter((x) => !x.round || x.round === r.local)
              .map(
                (x) =>
                  `<p>${escapeText(x.source)}: ${escapeText(x.rationale)}</p>`,
              )
              .join("")}<code>${escapeText(r.key)}</code></details></article>`,
        )
        .join("")
    : `<p>${window.agentState?.campaign_id === current?.id ? "No design rounds yet." : "Loading round history…"}</p>`;
  const designRun = runs.find((r) => r.kind !== "reference_control");
  $("runProgress").innerHTML = designRun
    ? `<p class="eyebrow">Round ${latest.number} · ${escapeText(designRun.status.replaceAll("_", " "))}</p><h2>${designRun.status === "running" ? "Generating and evaluating the batch" : "Saved batch execution"}</h2><p>${escapeText(designRun.reason)}</p><ol class="generation-steps">${[
        ["generate", "Backbones", "Backbones"],
        ["sequence", "Sequences", "Sequence batches"],
        ["predict", "Binding prediction", "Complex predictions"],
      ]
        .map(
          ([kind, name, label]) =>
            `<li><strong>${name}</strong><span>${label}: ${designRun.jobs.filter((j) => j.kind === kind && j.status === "completed").length} / ${Math.max(designRun.jobs.filter((j) => j.kind === kind).length, designRun.initial_backbones * designRun.round * (kind === "predict" ? designRun.sequences_per_backbone : 1))} planned</span></li>`,
        )
        .join(
          "",
        )}<li><strong>Assessment</strong><span>${designRun.candidates.filter((c) => c.assessment).length} / ${Math.max(designRun.candidates.length, designRun.initial_backbones * designRun.round * designRun.sequences_per_backbone)} planned assessments</span></li></ol>${designRun.status === "running" ? `<button data-run-stop="${designRun.id}">Stop further submissions</button><p class="muted">Already submitted work may finish; its evidence is retained.</p>` : `<button data-step="review" class="primary">View results</button>`}`
    : window.agentState?.campaign_id === current?.id && window.agentState?.decision_options?.run_design?.current
      ? '<h2>Your design plan is ready</h2><p>Review and approve it in Design plan to start the first round. Progress appears here once it runs.</p><button data-step="plan" class="primary">Review plan →</button>'
      : '<h2>No design batch has started</h2><p>Prepare a design plan before starting a round. Progress appears here once it runs.</p><button data-step="plan" class="primary">Open Design plan</button>';
  const inner = $("runProgress").querySelector(".generation-steps");
  const progressByName = {};
  if (inner) {
    for (const li of inner.querySelectorAll("li"))
      progressByName[li.querySelector("strong").textContent] =
        li.querySelector("span").textContent.match(/\d+\s*\/\s*\d+/)?.[0] ||
        "Not run";
    if (progressByName.Sequences) progressByName.Sequences += " batches";
    progressByName["Binding-site placement"] = progressByName.Assessment;
    inner.remove();
  }
  if (designRun?.fold_protocol) {
    const completed = designRun.candidates.filter(
      (c) => c.folding?.status === "complete",
    ).length;
    progressByName.Folding = `${completed} / ${designRun.initial_backbones * designRun.round * designRun.sequences_per_backbone}`;
  }
  if (designRun?.science_spec) {
    const report = agent?.stage_reports?.[`${designRun.id}:${designRun.round}`];
    for (const s of report?.stages || []) {
      if (["backbones", "sequences"].includes(s.stage)) continue;
      progressByName[s.name] = s.skipped === s.candidates && s.candidates ? "Skipped" : s.optional ? "Optional" : s.not_applicable === s.candidates && s.candidates ? "Not applicable" : s.candidates ? `${s.measured} / ${s.candidates}` : "Waiting for candidates";
    }
    const spec = designRun.science_spec.spec;
    if (spec.occlusion.role === "not_applicable") progressByName.Occlusion = "Not evaluated";
    if (spec.panel.role === "not_applicable") {
      progressByName.Selectivity = "Not evaluated";
      progressByName.Breadth = "Not evaluated";
    }
    if (!designRun.candidates.length) progressByName.AF3 = "Optional";
    if (report) $("runProgress").insertAdjacentHTML("beforeend", `<div class="table-scroll"><table class="stage-counts"><caption>Counts describe candidates already created; later stages wait for generation and sequencing.</caption><thead><tr><th>Stage</th><th>Candidates</th><th>Complete</th><th>Rejected</th><th>Skipped</th><th>Missing</th></tr></thead><tbody>${report.stages.map(s => `<tr><th>${escapeText(s.name)}</th><td>${s.candidates}</td><td>${s.optional ? "Optional" : s.not_applicable === s.candidates && s.candidates ? "Not applicable" : s.measured}</td><td>${s.rejected}</td><td>${s.skipped || 0}</td><td>${s.missing}</td></tr>`).join("")}</tbody></table></div>`);
  }
  $("innerLoop").innerHTML = pipelineStages
    .map(
      ([name]) =>
        `<li${/\d+\s*\/\s*\d+/.test(progressByName[name] || "") ? ' class="has-progress"' : ""}><strong>${name}</strong><span>${progressByName[name] || "Not run"}</span></li>`,
    )
    .join("");
  if (
    run?.kind === "reference_control" &&
    ["running", "blocked"].includes(run.status)
  ) {
    $("runProgress").innerHTML =
      `<p class="eyebrow">Control predictions · ${escapeText(run.status)}</p><h2>${escapeText(run.protocol.title)}</h2><p>${escapeText(run.reason)}</p><ul>${run.candidates.map((c) => `<li>${escapeText(c.label || "Known pair")} · ${run.protocol?.kind === "matched_science" ? `${run.science_spec.spec.fold.samples} folding + ${run.science_spec.spec.complex.samples} complex samples` : `seed ${c.seed}`} · ${escapeText(run.jobs.find((j) => j.id === c.id)?.status || c.status)}</li>`).join("")}</ul><button data-step="discover">Inspect control protocol and evidence</button>${run.status === "running" ? `<button data-run-stop="${run.id}">Stop further control submissions</button>` : ""}`;
  }
  $("liveStart").hidden = !!runs.length;
  renderControl(state, runs).catch(notice);
  window.renderProposal?.();
  window.renderReadiness?.();
  window.renderNavigation?.();
  renderActivity();
};
$("runProgress").onclick = async (e) => {
  if (e.target.dataset.runStop) {
    try {
      await api("/api/live/stop", { id: e.target.dataset.runStop });
      await refreshScience();
    } catch (e) {
      notice(e);
    }
  }
};
async function refreshProject() {
  const [{ runs, af3 = [] }, reviews] = await Promise.all([
    api("/api/project"),
    api("/api/reviews"),
  ]);
  const designs = runs.filter((r) => r.kind !== "reference_control");
  const candidates = designs
    .flatMap((r) => r.candidates)
    .filter((c) => c.status === "predicted");
  const controls = runs.filter(
    (r) =>
      r.kind === "reference_control" &&
      r.protocol?.kind !== "variant_diagnostic",
  );
  const latestBuild = reviews[0],
    checked = reviews.find((r) => r.attempts.length)?.attempts.at(-1);
  $("projectDetail").innerHTML =
    `<div class="utility-grid"><section><h2>Application</h2><p>Discovery → design → prediction → agent review.</p><p class="muted">The browser and manual notebook use one engine and saved history.</p><p>${latestBuild && !latestBuild.attempts.length ? "A code update is in progress. " : ""}${checked ? `Latest recorded checks: <strong>${escapeText(checked.status)}</strong>.` : "No build checks recorded yet."}</p><button data-open-build>View build review</button></section><section><h2>Scientific results</h2><p><strong>${candidates.length}</strong> Boltz design predictions across all loops: <strong>${designs.reduce((n, r) => n + r.round, 0)}</strong> rounds.</p><p><strong>${candidates.filter((c) => c.assessment === "passes exploratory checks").length}</strong> pass the computational screen.</p><p class="muted">Known-binder controls: ${controls.filter((r) => r.verdict === "Reference pose recovered").length} of ${controls.length} Boltz control batches recovered the reference position (${controls.flatMap((r) => r.candidates).filter((c) => c.status === "predicted").length} predictions); ${af3.filter((r) => r.result?.criterion?.passed).length} of ${af3.filter((r) => r.result).length} AF3 tests did.</p></section><section><h2>What remains</h2><ul><li>Complete your manual end-to-end walkthrough.</li><li>Find new candidates that meet the case’s full acceptance criteria.</li><li>Finish the complete scientific export and release review.</li></ul><p class="muted">Passing app checks does not establish a successful binder.</p></section></div>`;
  $("projectDetail").querySelector("[data-open-build]").onclick = () =>
    workspaceView("review");
}
showPanel("review");

const importLimits = document.createElement("details");
importLimits.innerHTML =
  "<summary>Advanced local evidence-import limits</summary>";
const oldLimits = $("roundCap").closest("label").parentElement;
oldLimits.replaceWith(importLimits);
importLimits.append(oldLimits);
$("planEditor").querySelector("summary").textContent =
  "Advanced reference-import steps";

let af3Rows = [];
function renderReviewResults() {
  const latest = designRounds.at(-1);
  const rows = [];
  for (const r of scientificRuns.filter(
    (r) => r.kind === "reference_control",
  )) {
    const diagnostic = r.protocol?.kind === "variant_diagnostic";
    if (diagnostic) continue; // Kept with the known-binder comparison details.
    rows.push([
      r.protocol?.kind === "matched_science" ? "Known binder · matched Boltz settings" : "Known binder · earlier Boltz settings",
      r.protocol?.kind === "matched_science" ? r.candidates.reduce((n, c) => n + (c.complex?.completed_samples || 0), 0) : r.candidates.filter((c) => c.status === "predicted").length,
      r.verdict === "Reference pose recovered"
        ? "Reference-position check passed"
        : r.verdict
          ? "Reference-position check failed"
          : r.status,
      "controls",
      "",
    ]);
  }
  for (const r of af3Rows)
    rows.push([
      "Known binder · AF3",
      r.result ? 1 : 0,
      r.result
        ? r.result.criterion.passed
          ? "Reference-position check passed"
          : "Reference-position check failed"
        : r.status,
      "af3",
      "",
    ]);
  const analysis = window.agentState?.analysis;
  if (analysis) {
    rows.push([
      "Saved-file analysis",
      Object.keys(analysis.checks).length,
      "Positions, inputs and controls inspected",
      "analysis",
      "",
    ]);
    const geometry = analysis.checks.geometry || [];
    $("analysisEvidence").innerHTML =
      `<p>Measured from saved coordinates and requests.</p><div class="table-scroll"><table><thead><tr><th>Candidate</th><th>Generated hotspot hits</th><th>Predicted hits</th><th>Pose displacement</th></tr></thead><tbody>${geometry.map((g) => `<tr><td>${escapeText(g.candidate_id)}</td><td>${escapeText((g.generated_hotspot_hits || []).join(", ") || "None")}</td><td>${escapeText((g.prediction?.hotspot_hits || []).join(", ") || "None")}</td><td>${g.prediction?.target_aligned_pose_rmsd_angstrom?.toFixed(1) ?? "Unmeasured"} Å</td></tr>`).join("")}</tbody></table></div><p class="muted">Input identities and controls checked. Pose agreement does not establish binding.</p><details><summary>Analysis receipt</summary><pre>${escapeText(JSON.stringify(analysis, null, 2))}</pre></details>`;
  }
  $("reviewResults").innerHTML = rows.length
    ? `<div class="table-scroll"><table><thead><tr><th>Evidence</th><th>Completed</th><th>Result</th><th></th></tr></thead><tbody>${rows.map(([title, n, outcome, kind, key]) => `<tr><td>${escapeText(title)}</td><td>${n}</td><td>${escapeText(outcome)}</td><td><button class="text-button" data-evidence="${kind}" data-round-key="${key}" aria-label="Inspect ${escapeText(title)}">Inspect</button></td></tr>`).join("")}</tbody></table></div>`
    : '<p class="muted">No scientific results yet.</p>';
}
$("reviewResults").onclick = (e) => {
  const b = e.target.closest("[data-evidence]");
  if (b) openEvidence(b.dataset.evidence, b.dataset.roundKey);
};
async function refreshAf3() {
  if (!current) return;
  const id = current.id;
  const rows = await api("/api/af3/" + id);
  if (current?.id !== id) return;
  af3Rows = rows;
  renderReviewResults();
  const home = $("af3Status");
  const detailsOpen = [...home.querySelectorAll("details")].map((d) => d.open);
  home.hidden = !rows.length;
  home.innerHTML = rows
    .map((r) => {
      const total = r.prior_reserved_usd + r.reserved_usd;
      const metrics = r.result?.measurements;
      const deadline = r.shutdown_at
        ? new Date(r.shutdown_at * 1000).toLocaleTimeString([], {
            hour: "numeric",
            minute: "2-digit",
          })
        : "";
      return `<p class="eyebrow">Joint AF3 test</p><h2>${escapeText(r.status)}</h2><p>One known-pair prediction · one seed · one sample. ${r.active ? `Shutdown request no later than ${escapeText(deadline)}. Guard last checked ${r.guard_age_seconds ?? "unknown"} seconds ago.` : ""}</p><p>$${total.toFixed(2)} reserved against the explicitly approved $${r.total_cap_usd.toFixed(2)} total, including prior design/adviser work. Reserved amounts are not invoices.</p>${metrics ? `<p><strong>DockQ ${metrics.dockq.toFixed(3)}</strong> · ipTM ${r.result.reported_confidence.iptm.toFixed(2)} · target-aligned binder placement ${metrics.target_aligned_pose_rmsd_angstrom.toFixed(2)} Å · ${r.result.criterion.passed ? "single-seed reference-pose criterion met" : "single-seed reference-pose criterion not met"}</p><p class="muted">This AF3 result is separate from the saved adviser review below. Review the control evidence before planning more paid work.</p><p><a href="/api/af3-file/${r.id}/predicted.cif" target="_blank">Prediction coordinates</a> · <a href="/api/af3-file/${r.id}/result.json" target="_blank">Scoring and confidence</a></p>` : ""}${r.closed ? `<p>Cloud shutdown verified after ${(r.closed.elapsed_seconds / 60).toFixed(1)} minutes. Conservative AF3 lifecycle estimate: $${r.closed.estimated_cost_usd.toFixed(2)}; invoice not verified.</p>` : ""}${r.comparison_available ? `<details><summary>Compare predicted and reference poses</summary><img src="/api/af3-file/${r.id}/protein-comparison.png" alt="Saved AF3 prediction compared with its deposited reference after target alignment" style="max-width:100%"><a href="/api/af3-file/${r.id}/protein-comparison.pdf" target="_blank">Download comparison PDF</a></details>` : ""}${r.error ? `<p>${escapeText(r.error.error)}</p>` : ""}<details><summary>AF3 evidence and limits</summary><p>${escapeText(r.interpretation)}</p><p>The supervised guard requests early shutdown; cloud teardown is asynchronous. Closure is reported only after the owned endpoint is absent and deployment operations are finished.</p><a href="/api/af3-file/${r.id}/request.json" target="_blank">Frozen request</a>${r.closed ? ` · <a href="/api/af3-file/${r.id}/closed.json" target="_blank">Shutdown receipt</a>` : ""}</details>`;
    })
    .join("");
  home
    .querySelectorAll("details")
    .forEach((d, i) => (d.open = !!detailsOpen[i]));
  const active = rows.find((r) => r.active);
  if (active) {
    home.dataset.active = "true";
    home.dataset.status =
      active.status + " · supervised AF3 control test · details in Review";
    $("campaignStatus").textContent = home.dataset.status;
  } else if (home.dataset.active === "true") {
    home.dataset.active = "false";
    workspaceSerial = "";
  }
}
setInterval(() => refreshAf3().catch(notice), 5000);
refreshAf3().catch(notice);
