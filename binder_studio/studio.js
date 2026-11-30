const $ = (id) => document.getElementById(id);
const escapeText = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const when = (t) => new Date(t * 1000).toLocaleTimeString();
let current = null,
  reviewJson = "",
  busy = false,
  selected = "";
let catalogue = [],
  draftCase = null,
  evidenceVersion = "";
let workspaceReloadPending = false;
async function api(path, data) {
  const options = data
    ? {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      }
    : {};
  const response = await fetch(path, options),
    result = await response.json();
  if (!response.ok) {
    if (!data && response.status === 404 && result.error === "Unknown campaign." && !workspaceReloadPending) {
      workspaceReloadPending = true;
      window.location.reload();
    }
    throw Error(result.error);
  }
  return result;
}
function notice(error) {
  $("notice").textContent = error.message;
}
function show(state) {
  current = state;
  $("campaignHeading").classList.add("sr-only");
  $("history").parentElement.hidden = false;
  selected = state.id;
  $("live").hidden = false;
  $("empty").hidden = true;
  const done = state.completed.length,
    plan = state.case.rounds[done],
    active = state.status === "running",
    closed = state.status === "stopped";
  $("title").textContent = state.case.objective;
  $("campaignHeading").textContent = state.display?.label || "Campaign";
  $("reason").textContent = state.reason;
  $("proposal").textContent = (closed || !plan)
    ? ""
    : "Round " + (done + 1) + " · " + plan.label;
  $("why").textContent = (closed || !plan)
    ? ""
    : plan.reason +
      " Next checkpoint: " +
      (state.stage === "reserve"
        ? "reserve new reads."
        : "collect reserved records.");
  const metric = (name, value) =>
    "<dt>" + name + '</dt><dd class="metric">' + escapeText(value) + "</dd>";
  $("limits").innerHTML =
    metric("Completed rounds", done + " / " + state.limits.rounds) +
    metric(
      "Reserved local evidence reads",
      state.requests + " / " + state.limits.requests,
    ) +
    metric(
      "Elapsed limit",
      state.limits.seconds +
        " s" +
        (state.deadline
          ? " · ends " + when(state.deadline)
          : " · starts on run"),
    );
  document.querySelectorAll("[data-action]").forEach((b) => {
    b.hidden =
      closed ||
      (b.dataset.action === "pause"
        ? !active
        : b.dataset.action !== "finish" && active);
  });
  $("results").innerHTML = done
    ? "<table><thead><tr><th>Import step</th><th>Sources</th><th>New reads</th><th>Reused</th></tr></thead><tbody>" +
      state.completed
        .map(
          (r, i) =>
            "<tr><td>" +
            (i + 1) +
            ". " +
            escapeText(r.label) +
            "</td><td>" +
            r.records.map(escapeText).join(", ") +
            "</td><td>" +
            r.new +
            "</td><td>" +
            r.reused +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table>"
    : '<p class="muted">No sources imported yet.</p>';
  showEvidence(state);
  showPreparation(state);
  refreshScience()
    .then(() => window.refreshAgents?.())
    .catch(notice);
  $("events").innerHTML = state.events
    .map(
      (e) =>
        "<li><time>" +
        when(e.time) +
        "</time> " +
        escapeText(e.message) +
        "</li>",
    )
    .join("");
}
async function list(key) {
  const labels = await api("/api/campaign-labels");
  const ids = labels.map((c) => c.id);
  $("history").hidden = !ids.length;
  $("newCampaign").hidden = !!ids.length;
  $("history").innerHTML =
    ids
      .map(
        (id) =>
          '<option value="' +
          id +
          '">' +
          escapeText(labels.find((c) => c.id === id).label) +
          "</option>",
      )
      .join("") + '<option value="__new__">＋ New campaign</option>';
  if (ids.length) {
    selected = key || ids[0];
    $("history").value = selected;
    show(await api("/api/campaigns/" + selected));
  } else {
    $("empty").hidden = false;
  }
}
function sourceLink(label, url) {
  return typeof url === "string" && url.startsWith("https://")
    ? '<a target="_blank" rel="noopener" href="' +
        escapeText(url) +
        '">' +
        escapeText(label) +
        "</a>"
    : escapeText(label);
}
function caseDetails(data) {
  if (!data || !data.roles) return "";
  return (
    "<h2>" +
    escapeText(data.title || "Your target") +
    "</h2><p>" +
    escapeText(data.description) +
    "</p>" +
    '<div class="grid">' +
    data.roles
      .map(
        (r) =>
          "<div><h3>" +
          escapeText(r.role) +
          " · " +
          escapeText(r.name) +
          "</h3><p>Chain " +
          escapeText(r.chain) +
          '</p><p class="muted">' +
          escapeText(r.detail) +
          "</p></div>",
      )
      .join("") +
    "</div>" +
    "<h3>Controls</h3><ul>" +
    data.controls
      .map(
        (c) =>
          "<li><strong>" +
          escapeText(c.name) +
          "</strong> · " +
          escapeText(c.purpose) +
          "</li>",
      )
      .join("") +
    "</ul>" +
    (data.controls.length ? "" : "<p>No measured binder control supplied yet.</p>") +
    "<details><summary>Construct and sources</summary><p>" +
    escapeText(data.context) +
    "</p>" +
    data.sources.map((s) => sourceLink(s.label, s.url)).join(" · ") +
    "</details>"
  );
}
function chooseCase() {
  draftCase =
    catalogue.find((c) => c.id === $("caseChoice").value)?.case || null;
  $("objective").value = draftCase?.objective || "";
  $("campaignName").value = draftCase?.metadata?.title || "New campaign";
  $("plans").value = JSON.stringify(draftCase?.rounds || [], null, 2);
  $("casePreview").innerHTML = caseDetails(draftCase?.metadata);
  $("planEditor").open = false;
  $("planEditor").hidden = !draftCase;
  $("roundCap").closest("details").hidden = !draftCase;
}
async function setup() {
  const [cases, example] = await Promise.all([
    api("/api/cases"),
    api("/api/example"),
  ]);
  catalogue = [...cases];
  if (example) catalogue.push({ id: "", case: example });
  $("caseChoice").innerHTML =
    '<option value="custom">My own target (start here)</option>' + catalogue
      .map(
        (c) =>
          '<option value="' +
          escapeText(c.id) +
          '">' +
          escapeText(c.case.metadata?.title || "Synthetic walkthrough") +
          "</option>",
      )
      .join("");
  chooseCase();
  $("setup").hidden = false;
  $("campaignHeading").classList.remove("sr-only");
  $("campaignHeading").textContent = "New campaign";
  $("history").parentElement.hidden = true;
  $("live").hidden = true;
  $("empty").hidden = true;
  $("objective").focus();
}
$("caseChoice").onchange = chooseCase;
$("newCampaign").onclick = () => setup().catch(notice);
$("cancelSetup").onclick = () => {
  $("setup").hidden = true;
  $("history").parentElement.hidden = false;
  if (current) show(current);
  else $("empty").hidden = false;
};
$("settings").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const state = await api("/api/campaigns", {
      name: $("campaignName").value,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      case_revision: catalogue.find((c) => c.id === $("caseChoice").value)
        ?.revision,
      case_id: $("caseChoice").value === "custom" ? "" : $("caseChoice").value,
      case: {
        objective: $("objective").value,
        rounds: draftCase ? JSON.parse($("plans").value) : [],
        ...(!draftCase ? {metadata: {workflow: "new_target"}} : {}),
      },
      limits: {
        rounds: $("roundCap").valueAsNumber,
        requests: $("readCap").valueAsNumber,
        seconds: $("timeCap").valueAsNumber,
      },
    });
    $("setup").hidden = true;
    $("notice").textContent = "";
    await list(state.id);
  } catch (error) {
    notice(error);
  }
};
$("history").onchange = async (e) => {
  if (e.target.value === "__new__") {
    e.target.value = selected;
    return setup().catch(notice);
  }
  selected = e.target.value;
  try {
    show(await api("/api/campaigns/" + selected));
  } catch (error) {
    notice(error);
  }
};
document.querySelectorAll("[data-action]").forEach(
  (b) =>
    (b.onclick = async () => {
      if (busy) return;
      busy = true;
      try {
        show(
          await api("/api/command", {
            id: current.id,
            version: current.version,
            action: b.dataset.action,
          }),
        );
        $("notice").textContent = "";
      } catch (error) {
        notice(error);
      } finally {
        busy = false;
      }
    }),
);
function walkthrough(r) {
  const latest = r.attempts.at(-1);
  if (!latest) return "";
  const notes = r.walkthroughs.filter((n) => n.head === latest.head);
  return (
    "<h3>Your walkthrough</h3>" +
    (notes.length
      ? notes.map((n) => "<p>" + escapeText(n.note) + "</p>").join("")
      : '<p class="muted">Awaiting your hands-on review of this version.</p>') +
    '<button data-turn="' +
    escapeText(r.id) +
    '" data-head="' +
    escapeText(latest.head) +
    '">Record walkthrough note</button>'
  );
}
$("reviews").onclick = async (e) => {
  if (!e.target.dataset.turn) return;
  const note = prompt("What worked in your walkthrough? What needs changing?");
  if (!note?.trim()) return;
  try {
    await api("/api/walkthrough", {
      turn: e.target.dataset.turn,
      head: e.target.dataset.head,
      note: note.trim(),
    });
    await refresh();
  } catch (error) {
    notice(error);
  }
};
function buildTurn(r) {
  return `<section class="build-turn"><h2>${escapeText(r.goal)}</h2><p>${escapeText(r.acceptance)}</p>${
    r.attempts.length
      ? [...r.attempts]
          .reverse()
          .map(
            (a, index) =>
              `<details ${index === 0 ? "open" : ""}><summary>${escapeText(a.status)} · ${a.checks.filter((c) => c.status === "passed").length} / ${a.checks.length} checks passed · ${escapeText(a.head.slice(0, 9))}</summary>${a.checks.map((c) => `<details><summary>${escapeText(c.name)} · ${escapeText(c.status)}</summary><pre>${escapeText(c.output || "Running…")}</pre></details>`).join("")}<details><summary>Changed files and code</summary><pre>${escapeText(a.files)}</pre><pre>${escapeText(a.diff)}</pre><small>Preview limited to 32,000 characters. The commit contains the full change.</small></details></details>`,
          )
          .join("")
      : '<p class="build-status">In progress · checks pending</p>'
  }${walkthrough(r)}</section>`;
}
function renderReviews(rows) {
  const serial = JSON.stringify(rows);
  if (serial === reviewJson) return;
  reviewJson = serial;
  $("reviews").innerHTML = rows.length
    ? `<p class="eyebrow">Latest code update</p>${buildTurn(rows[0])}${
        rows.length > 1
          ? `<details class="build-history"><summary>Earlier updates · ${rows.length - 1}</summary>${rows
              .slice(1)
              .map(
                (r) =>
                  `<details><summary>${escapeText(r.goal)} · ${escapeText(r.attempts.at(-1)?.status || "Checks pending")}</summary>${buildTurn(r)}</details>`,
              )
              .join("")}</details>`
          : ""
      }`
    : "<section>No coding turn has been recorded in this workspace.</section>";
}
function switchTab(review) {
  $("reviewView").hidden = !review;
  $("campaignView").hidden = review;
  $("campaignTab").setAttribute("aria-current", String(!review));
  $("reviewTab").setAttribute("aria-current", String(review));
  refresh().catch(notice);
}
$("campaignTab").onclick = () => switchTab(false);
$("reviewTab").onclick = () => switchTab(true);
async function refresh() {
  if (!$("reviewView").hidden) return renderReviews(await api("/api/reviews"));
  if (selected && !busy) {
    await refreshScience();
    const key = selected;
    const state = await api("/api/campaigns/" + key);
    if (
      key === selected &&
      !busy &&
      $("setup").hidden &&
      (!current || state.version > current.version)
    )
      show(state);
  }
}
list().catch(notice);
setInterval(() => refresh().catch(notice), 700);

function showEvidence(state) {
  const identity = state.id + ":" + state.version;
  if (identity === evidenceVersion) return;
  evidenceVersion = identity;
  const records = Object.entries(state.evidence || {});
  $("caseContext").hidden = !state.case.metadata;
  $("caseContext").innerHTML = caseDetails(state.case.metadata);
  $("evidenceSection").hidden = !records.length;
  $("evidence").innerHTML = records
    .map(([id, r]) => {
      let contents = "";
      if (r.chains)
        contents =
          "<table><thead><tr><th>Role / chain</th><th>Deposited residues</th><th>Modeled</th><th>Missing</th></tr></thead><tbody>" +
          r.chains
            .map(
              (c) =>
                "<tr><td>" +
                escapeText(c.role) +
                " / " +
                escapeText(c.chain) +
                "</td><td>" +
                c.deposited +
                "</td><td>" +
                c.resolved +
                "</td><td>" +
                c.missing.length +
                "</td></tr>",
            )
            .join("") +
          "</tbody></table>" +
          "<details><summary>Author residue mapping and coordinate gaps</summary>" +
          r.chains
            .map(
              (c) =>
                "<h3>Chain " +
                escapeText(c.chain) +
                "</h3><p>" +
                c.residues
                  .map((x) => escapeText(x.name + " " + x.residue))
                  .join(", ") +
                "</p><p>Missing · " +
                c.missing
                  .map((x) => escapeText(x.name + " " + x.residue))
                  .join(", ") +
                "</p>",
            )
            .join("") +
          "</details>";
      if (r.patch && r.operation !== "target_surface")
        contents =
          "<p><strong>Target patch at " +
          r.cutoff_angstrom +
          " Å</strong></p><p>" +
          r.patch
            .map((x) => escapeText(x.chain + ":" + x.name + x.residue))
            .join(" · ") +
          "</p><details><summary>Residue-pair distances</summary><pre>" +
          r.contacts
            .map((x) =>
              escapeText(
                r.target_chain +
                  ":" +
                  x.target_residue +
                  " ↔ " +
                  r.reference_chain +
                  ":" +
                  x.reference_residue +
                  "  " +
                  x.distance_angstrom +
                  " Å",
              ),
            )
            .join("\n") +
          "</pre></details>";
      if (r.operation === "target_surface")
        contents = `<details><summary>Exposed residues · prepared ID → original author ID</summary><p>${r.patch.map(x => escapeText(`${x.residue} → ${x.author_residue} (${x.name}, relative exposure ${x.rsasa})`)).join(" · ")}</p></details>`;
      if (r.measurements)
        contents =
          "<table><thead><tr><th>Control</th><th>Reported observation</th><th>Basis</th></tr></thead><tbody>" +
          r.measurements
            .map(
              (m) =>
                "<tr><td>" +
                escapeText(m.control) +
                "</td><td>" +
                escapeText(m.observation) +
                "</td><td>" +
                escapeText(m.method) +
                "</td></tr>",
            )
            .join("") +
          "</tbody></table>";
      return (
        "<article><h3>" +
        escapeText(r.title) +
        '</h3><p class="muted">' +
        escapeText(r.kind) +
        " · " +
        escapeText(id) +
        "</p><p>" +
        escapeText(r.summary) +
        "</p>" +
        contents +
        '<p class="muted">' +
        escapeText(r.method || "") +
        "</p><p>" +
        sourceLink("Source", r.source) +
        "</p><details><summary>Evidence fingerprint</summary><code>" +
        escapeText(r.fingerprint) +
        "</code></details></article>"
      );
    })
    .join("");
  const inventory = records.map((x) => x[1]).find((r) => r.chains);
  const contacts = records.map((x) => x[1]).find((r) => r.patch);
  $("structureSection").hidden = !inventory;
  if (inventory) drawStructure(inventory.chains, contacts?.patch || []);
  $("adviceSection").hidden = !state.advice;
  if (state.advice)
    $("advice").innerHTML =
      '<p class="muted">' +
      escapeText(state.advice.kind) +
      "</p><p>" +
      escapeText(state.advice.recommendation) +
      "</p><details open><summary>Still to establish</summary><ul>" +
      state.advice.outstanding
        .map((s) => "<li>" + escapeText(s) + "</li>")
        .join("") +
      "</ul></details>";
}
$("export").onclick = () => {
  const data = new Blob([JSON.stringify(current, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(data),
    a = document.createElement("a");
  a.href = url;
  a.download = "campaign-" + current.id + ".json";
  a.click();
  URL.revokeObjectURL(url);
};

let preparationCase = "";
const designFields = {
  chain: "designChain",
  first_residue: "firstResidue",
  last_residue: "lastResidue",
  hotspots: "hotspots",
  backbones: "backbones",
  sequences_per_backbone: "sequences",
  binder_min_length: "binderMin",
  binder_max_length: "binderMax",
  seed: "seed",
  max_cost_usd: "budget",
};
function showPreparation(state) {
  const defaults = state.case.design_defaults;
  const available = Object.values(state.evidence || {}).some(
    (r) => ["interface_contacts", "target_surface"].includes(r.operation),
  );
  $("preparationSection").hidden =
    !defaults || !available || state.status === "running";
  if (!defaults) return;
  if (preparationCase !== state.id) {
    const settings = state.preparations?.at(-1)?.settings || defaults;
    Object.entries(designFields).forEach(([key, id]) => {
      $(id).value = Array.isArray(settings[key])
        ? settings[key].join(", ")
        : settings[key];
    });
    preparationCase = state.id;
  }
  $("preparations").innerHTML = (state.preparations || [])
    .map(
      (p) =>
        "<article><h3>" +
        escapeText(p.status) +
        " · " +
        p.sequence_slots +
        " sequence slots</h3>" +
        "<p>Target chain " +
        escapeText(p.settings.chain) +
        " · " +
        p.target_residues +
        " modeled residues · hotspots " +
        p.settings.hotspots.map(escapeText).join(", ") +
        "</p>" +
        '<p><a href="/api/target/' +
        state.id +
        "/" +
        p.id +
        '" download="target-' +
        p.id +
        '.pdb">Download target-only coordinates</a></p>' +
        "<p>" +
        escapeText(p.budget_status) +
        "</p><ul>" +
        p.prerequisites.map((x) => "<li>" + escapeText(x) + "</li>").join("") +
        "</ul>" +
        "<details><summary>Input identity and selection method</summary><code>" +
        escapeText(p.target_sha256) +
        "</code><p>" +
        escapeText(p.method) +
        "</p></details></article>",
    )
    .join("");
}
$("prepareForm").onsubmit = async (event) => {
  event.preventDefault();
  const settings = {};
  Object.entries(designFields).forEach(([key, id]) => {
    settings[key] =
      key === "chain"
        ? $(id).value
        : key === "hotspots"
          ? $(id)
              .value.split(",")
              .map((x) => x.trim())
              .filter(Boolean)
          : $(id).valueAsNumber;
  });
  try {
    show(
      await api("/api/prepare", {
        id: current.id,
        version: current.version,
        settings,
      }),
    );
    $("notice").textContent = "";
  } catch (error) {
    notice(error);
  }
};

let scienceJSON = "";
async function refreshScience() {
  if (!selected) return;
  const campaign = selected;
  const runs = await api("/api/live/" + campaign);
  if (campaign !== selected) return;
  const plans = current?.preparations || [];
  $("liveStart").hidden = !plans.length;
  const options = plans
    .map(
      (p) =>
        '<option value="' +
        p.id +
        '">' +
        escapeText(p.status) +
        " · " +
        p.settings.chain +
        " · " +
        p.target_residues +
        " residues · " +
        p.id.slice(0, 6) +
        "</option>",
    )
    .join("");
  if ($("livePreparation").innerHTML !== options)
    $("livePreparation").innerHTML = options;
  const serial = JSON.stringify(runs);
  window.renderWorkspace?.(current, runs);
  if (scienceJSON === serial) return;
  scienceJSON = serial;
  const designRuns = runs.filter((r) => r.kind !== "reference_control");
  $("science").innerHTML = designRuns.length
    ? designRuns
        .map((run) => {
          const count = (kind) =>
            run.jobs.filter((j) => j.kind === kind && j.status === "completed")
              .length;
          const job = run.jobs.find(
            (j) => !["completed", "deferred"].includes(j.status),
          );
          return (
            "<article><h3>" +
            escapeText(run.reason) +
            "</h3><p>Round " +
            run.round +
            " · " +
            escapeText(run.status) +
            " · " +
            count("generate") +
            " backbones · " +
            run.candidates.length +
            " sequences · " +
            count("predict") +
            " predictions</p>" +
            "<p>Reserved $" +
            run.reserved_usd.toFixed(2) +
            " of $" +
            run.limits.max_cost_usd.toFixed(2) +
            " · " +
            run.remote_requests +
            " provider submissions</p>" +
            (job
              ? "<p>Current step · " +
                escapeText(job.kind) +
                " · " +
                escapeText(job.id) +
                " · " +
                escapeText(job.status) +
                "</p>"
              : "") +
            '<div class="table-scroll"><table><thead><tr><th>Candidate</th><th>Prediction</th><th>ipTM</th><th>Binder RMSD (Å)</th><th>Hotspot hits</th><th>Assessment</th></tr></thead><tbody>' +
            run.candidates
              .map(
                (c) =>
                  "<tr><td>" +
                  escapeText(c.id) +
                  "</td><td>" +
                  escapeText(c.status) +
                  "</td><td>" +
                  (c.confidence?.iptm?.toFixed(3) ?? "—") +
                  "</td><td>" +
                  (c.measurements?.binder_backbone_rmsd_angstrom?.toFixed(2) ??
                    "—") +
                  "</td><td>" +
                  (c.measurements
                    ? c.measurements.hotspot_hits.length +
                      " / " +
                      run.settings.hotspots.length
                    : "Not measured") +
                  "</td><td>" +
                  escapeText(c.assessment || "Pending") +
                  "</td></tr>",
              )
              .join("") +
            "</tbody></table></div>" +
            run.recommendations
              .map(
                (r) =>
                  "<details><summary>" +
                  escapeText(
                    r.action === "finish"
                      ? "Stop recommendation"
                      : "Follow-up recommendation",
                  ) +
                  " · " +
                  escapeText(r.source) +
                  "</summary><p><strong>" +
                  escapeText(r.source) +
                  "</strong> · " +
                  escapeText(r.rationale) +
                  "</p></details>" +
                  (!r.accepted && run.status === "awaiting_review"
                    ? '<button data-followup="' +
                      run.id +
                      '" data-proposal="' +
                      r.id +
                      '">' +
                      (r.action === "finish"
                        ? "Finish this pilot"
                        : "Run recommended follow-up") +
                      "</button>"
                    : ""),
              )
              .join("") +
            (run.status === "blocked"
              ? '<button data-resume="' +
                run.id +
                '">Resume saved work</button>' +
                (job?.kind === "generate" && job.status === "reserved"
                  ? '<button data-defer="' +
                    run.id +
                    '">Continue remaining planned work</button><p>The unresolved submission stays counted and will not be repeated.</p>'
                  : "")
              : "") +
            (run.status === "running"
              ? '<button data-stop="' +
                run.id +
                '">Stop further submissions</button>'
              : "") +
            "<details><summary>Scientific execution history and limits</summary><p>" +
            escapeText(run.billing_note) +
            "</p><ul>" +
            run.events
              .map(
                (e) =>
                  "<li>" +
                  when(e.time) +
                  " · " +
                  escapeText(e.message) +
                  "</li>",
              )
              .join("") +
            "</ul></details></article>"
          );
        })
        .join("")
    : '<p class="muted">No real generation or predictions have started for this campaign.</p>';
}
$("liveForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("/api/live/start", {
      campaign_id: selected,
      preparation_id: $("livePreparation").value,
      max_cost_usd: $("liveBudget").valueAsNumber,
      backbones: $("liveBackbones").valueAsNumber,
      sequences: $("liveSequences").valueAsNumber,
    });
    $("notice").textContent = "";
    $("liveStart").open = false;
    await refreshScience();
  } catch (error) {
    notice(error);
  }
};
$("science").onclick = async (event) => {
  const id =
    event.target.dataset.followup ||
    event.target.dataset.stop ||
    event.target.dataset.resume ||
    event.target.dataset.defer;
  if (!id) return;
  try {
    await api(
      event.target.dataset.followup
        ? "/api/live/accept"
        : event.target.dataset.stop
          ? "/api/live/stop"
          : "/api/live/resume",
      {
        id,
        proposal_id: event.target.dataset.proposal,
        defer_unknown: !!event.target.dataset.defer,
      },
    );
    await refreshScience();
  } catch (error) {
    notice(error);
  }
};

$("connectionForm").onsubmit = async (e) => {
  e.preventDefault();
  const keys = {};
  for (const name of ["NVIDIA_API_KEY", "BOLTZ_API_KEY", "OPENAI_API_KEY"]) {
    const value = $(name).value.trim();
    if (value) keys[name] = value;
  }
  try {
    await api("/api/connections", keys);
    for (const name of Object.keys(keys)) $(name).value = "";
    $("connectionStatus").textContent =
      "Credentials updated for this server session.";
  } catch (error) {
    notice(error);
  }
};
$("preflight").onclick = async () => {
  try {
    const result = await api("/api/live/preflight", {
      campaign_id: selected,
      preparation_id: $("livePreparation").value,
    });
    $("connectionStatus").textContent =
      result.status === "ready"
        ? "Boltz cost check succeeded. No GPU job was submitted."
        : result.reason;
  } catch (error) {
    notice(error);
  }
};
