/* An offline C-alpha trace viewer. Residue identities come from saved evidence. */
let structurePoints = [],
  structurePatch = new Set(),
  angleX = -0.25,
  angleY = 0.5,
  projected = [];
function drawStructure(chains, patch) {
  structurePatch = new Set(patch.map((r) => r.chain + ":" + r.residue));
  structurePoints = chains.flatMap((c) =>
    c.residues
      .filter((r) => r.xyz)
      .map((r) => ({ ...r, chain: c.chain, role: c.role })),
  );
  paintStructure();
}
function paintStructure() {
  const canvas = document.getElementById("structure"),
    ctx = canvas.getContext("2d");
  canvas.width = canvas.clientWidth;
  canvas.height = canvas.clientHeight;
  const width = canvas.width,
    height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  if (!structurePoints.length) return;
  const center = [0, 1, 2].map(
    (i) =>
      structurePoints.reduce((s, p) => s + p.xyz[i], 0) /
      structurePoints.length,
  );
  const points = structurePoints.map((p) => {
    const [x, y, z] = p.xyz.map((v, i) => v - center[i]);
    const xx = x * Math.cos(angleY) + z * Math.sin(angleY),
      zz = -x * Math.sin(angleY) + z * Math.cos(angleY);
    return {
      ...p,
      rx: xx,
      ry: y * Math.cos(angleX) - zz * Math.sin(angleX),
      rz: y * Math.sin(angleX) + zz * Math.cos(angleX),
    };
  });
  const xs = points.map((p) => p.rx),
    ys = points.map((p) => p.ry);
  const scale = Math.min(
    (width - 36) / (Math.max(...xs) - Math.min(...xs)),
    (height - 36) / (Math.max(...ys) - Math.min(...ys)),
  );
  projected = points.map((p) => ({
    ...p,
    x: width / 2 + p.rx * scale,
    y: height / 2 - p.ry * scale,
  }));
  const color = (p) =>
    structurePatch.has(p.chain + ":" + p.residue)
      ? "#a52071"
      : p.role === "target"
        ? "#147769"
        : "#b65d1f";
  projected.forEach((p, i) => {
    const previous = projected[i - 1];
    ctx.strokeStyle = color(p);
    ctx.lineWidth = 2.3;
    if (
      previous &&
      previous.chain === p.chain &&
      Math.hypot(...p.xyz.map((v, j) => v - previous.xyz[j])) < 4.5
    ) {
      ctx.beginPath();
      ctx.moveTo(previous.x, previous.y);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    }
  });
  [...projected]
    .sort((a, b) => a.rz - b.rz)
    .forEach((p) => {
      ctx.fillStyle = color(p);
      ctx.beginPath();
      ctx.arc(
        p.x,
        p.y,
        structurePatch.has(p.chain + ":" + p.residue) ? 4.5 : 2,
        0,
        2 * Math.PI,
      );
      ctx.fill();
    });
}
const structureCanvas = document.getElementById("structure");
let drag = null;
structureCanvas.onpointerdown = (e) => {
  drag = [e.clientX, e.clientY];
  structureCanvas.setPointerCapture(e.pointerId);
};
structureCanvas.onpointerup = () => {
  drag = null;
};
structureCanvas.onpointercancel = () => {
  drag = null;
};
structureCanvas.onpointermove = (e) => {
  if (drag) {
    angleY += (e.clientX - drag[0]) * 0.012;
    angleX += (e.clientY - drag[1]) * 0.012;
    drag = [e.clientX, e.clientY];
    paintStructure();
    return;
  }
  const rect = structureCanvas.getBoundingClientRect(),
    x = ((e.clientX - rect.left) * structureCanvas.width) / rect.width,
    y = ((e.clientY - rect.top) * structureCanvas.height) / rect.height;
  const closest = projected.reduce(
    (best, p) =>
      Math.hypot(p.x - x, p.y - y) < Math.hypot(best.x - x, best.y - y)
        ? p
        : best,
    { x: Infinity, y: Infinity },
  );
  document.getElementById("residueHint").textContent =
    Math.hypot(closest.x - x, closest.y - y) < 14
      ? closest.role +
        " · chain " +
        closest.chain +
        " · " +
        closest.name +
        " " +
        closest.residue
      : "Hover over a residue to read its deposited chain and number.";
};

window.addEventListener("resize", paintStructure);

/* Saved prediction viewer. All geometry comes from the local evidence API. */
window.addEventListener("DOMContentLoaded", () => {
  const dialog = document.createElement("dialog");
  dialog.id = "proteinDialog";
  dialog.setAttribute("aria-labelledby", "proteinTitle");
  dialog.innerHTML = `<div class="bar"><h2 id="proteinTitle">Protein structure</h2><button id="closeProtein" autofocus>Close structure</button></div>
<p id="proteinEvidence"></p><div class="protein-legend"><span style="color:#147769">● Target</span><span style="color:#b65d1f">● Predicted binder</span><span style="color:#a52071">● Requested hotspots</span><span>○ Contacted target residues</span></div>
<canvas id="predictionCanvas" tabindex="0" aria-label="Rotatable C-alpha protein structure. Use arrow keys to rotate, plus or minus to zoom."></canvas>
<div class="bar"><button id="proteinZoomIn" aria-label="Zoom in on protein">+</button><button id="proteinZoomOut" aria-label="Zoom out of protein">−</button><button id="proteinReset">Reset view</button><label><input id="proteinOverlay" type="checkbox" checked> <span id="proteinComparison"></span></label></div>
<p id="proteinResidue" aria-live="polite">Drag to rotate. Tap a residue to identify it. Grey dashed trace is the comparison.</p><p id="proteinMeasurements"></p><p id="proteinExplanation" class="muted"></p><div id="proteinDownloads"></div>`;
  document.body.append(dialog);
  const el = (id) => document.getElementById(id);
  const canvas = el("predictionCanvas");
  let data,
    ax = -0.25,
    ay = 0.5,
    zoom = 1,
    down,
    displayed = [];
  function draw() {
    if (!data || !dialog.open) return;
    const width = canvas.clientWidth,
      height = canvas.clientHeight,
      dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, width, height);
    const points = data.traces.flatMap((t) =>
      t.residues.map((r) => ({
        ...r,
        role: t.role,
        label: t.label,
        chain: t.chain,
      })),
    );
    const center = [0, 1, 2].map(
      (k) => points.reduce((sum, p) => sum + p.xyz[k], 0) / points.length,
    );
    const rotated = points.map((p) => {
      const [x, y, z] = p.xyz.map((v, k) => v - center[k]),
        xx = x * Math.cos(ay) + z * Math.sin(ay),
        zz = -x * Math.sin(ay) + z * Math.cos(ay);
      return {
        ...p,
        rx: xx,
        ry: y * Math.cos(ax) - zz * Math.sin(ax),
        rz: y * Math.sin(ax) + zz * Math.cos(ax),
      };
    });
    const xs = rotated.map((p) => p.rx),
      ys = rotated.map((p) => p.ry);
    const scale =
      zoom *
      Math.min(
        (width - 50) / Math.max(1, Math.max(...xs) - Math.min(...xs)),
        (height - 50) / Math.max(1, Math.max(...ys) - Math.min(...ys)),
      );
    displayed = rotated.map((p) => ({
      ...p,
      x: width / 2 + p.rx * scale,
      y: height / 2 - p.ry * scale,
    }));
    const visible = (p) =>
      p.role !== "comparison" || el("proteinOverlay").checked;
    const color = (p) =>
      p.hotspot
        ? "#a52071"
        : { target: "#147769", binder: "#b65d1f", comparison: "#8e9691" }[
            p.role
          ];
    const segments = [];
    displayed.forEach((p, i) => {
      const q = displayed[i - 1];
      if (
        q &&
        q.role === p.role &&
        Math.hypot(...p.xyz.map((v, k) => v - q.xyz[k])) < 4.5 &&
        visible(p)
      )
        segments.push({ p, q, z: (p.rz + q.rz) / 2 });
    });
    segments
      .sort((a, b) => a.z - b.z)
      .forEach(({ p, q }) => {
        ctx.strokeStyle = color(p);
        ctx.lineWidth = p.role === "comparison" ? 1.5 : 2.5;
        ctx.globalAlpha = p.role === "comparison" ? 0.6 : 1;
        ctx.setLineDash(p.role === "comparison" ? [4, 3] : []);
        ctx.beginPath();
        ctx.moveTo(q.x, q.y);
        ctx.lineTo(p.x, p.y);
        ctx.stroke();
      });
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    displayed
      .filter((p) => visible(p) && p.role !== "comparison")
      .sort((a, b) => a.rz - b.rz)
      .forEach((p) => {
        ctx.fillStyle = color(p);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.hotspot ? 4.5 : 2, 0, 2 * Math.PI);
        ctx.fill();
        if (p.contact) {
          ctx.strokeStyle = "#244f43";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.hotspot ? 7 : 4.5, 0, 2 * Math.PI);
          ctx.stroke();
        }
      });
  }
  function inspect(event) {
    if (!data) return;
    const rect = canvas.getBoundingClientRect(),
      x = event.clientX - rect.left,
      y = event.clientY - rect.top;
    const p = displayed
      .filter((p) => p.role !== "comparison" || el("proteinOverlay").checked)
      .reduce(
        (a, p) =>
          Math.hypot(p.x - x, p.y - y) < Math.hypot(a.x - x, a.y - y) ? p : a,
        { x: Infinity, y: Infinity },
      );
    if (Math.hypot(p.x - x, p.y - y) < 15)
      el("proteinResidue").textContent =
        `${p.label} · ${p.name} · ${p.role === "target" ? "source " + data.target_source_chain + ":" + p.source_residue + " (prediction " + p.chain + ":" + p.residue + ")" : "chain " + p.chain + ":" + p.residue}${p.hotspot ? " · requested hotspot" : ""}${p.contact ? " · heavy-atom contact" : ""}`;
  }
  canvas.onpointerdown = (e) => {
    down = [e.clientX, e.clientY];
    canvas.setPointerCapture(e.pointerId);
    inspect(e);
  };
  canvas.onpointermove = (e) => {
    if (down) {
      ay += (e.clientX - down[0]) * 0.012;
      ax += (e.clientY - down[1]) * 0.012;
      down = [e.clientX, e.clientY];
      draw();
    } else inspect(e);
  };
  canvas.onpointerup = canvas.onpointercancel = () => {
    down = null;
  };
  const zoomBy = (n) => {
    zoom = Math.min(5, Math.max(0.4, zoom * n));
    draw();
  };
  canvas.onkeydown = (e) => {
    if (
      [
        "ArrowLeft",
        "ArrowRight",
        "ArrowUp",
        "ArrowDown",
        "+",
        "-",
        "=",
      ].includes(e.key)
    ) {
      e.preventDefault();
      if (e.key === "ArrowLeft") ay -= 0.15;
      if (e.key === "ArrowRight") ay += 0.15;
      if (e.key === "ArrowUp") ax -= 0.15;
      if (e.key === "ArrowDown") ax += 0.15;
      if (e.key === "+" || e.key === "=") zoomBy(1.2);
      if (e.key === "-") zoomBy(1 / 1.2);
      draw();
    }
  };
  el("proteinZoomIn").onclick = () => zoomBy(1.2);
  el("proteinZoomOut").onclick = () => zoomBy(1 / 1.2);
  el("proteinReset").onclick = () => {
    ax = -0.25;
    ay = 0.5;
    zoom = 1;
    draw();
  };
  el("proteinOverlay").onchange = draw;
  el("closeProtein").onclick = () => dialog.close();
  window.addEventListener("resize", draw);
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-protein-run]");
    if (!b) return;
    try {
      data = await api(
        `/api/protein/${b.dataset.proteinRun}/${b.dataset.proteinCandidate}?sample=${b.dataset.proteinSample || 1}`,
      );
      el("proteinTitle").textContent = b.dataset.proteinTitle || data.title;
      el("proteinEvidence").textContent =
        data.evidence_type + " · " + data.assessment;
      el("proteinComparison").textContent = data.comparison_label;
      el("proteinOverlay").checked = true;
      const m = data.measurements;
      el("proteinMeasurements").textContent =
        `Binder placement RMSD (target aligned): ${m.target_aligned_pose_rmsd_angstrom?.toFixed(2) ?? "unmeasured"} Å · Fold agreement RMSD (from complex): ${m.binder_backbone_rmsd_angstrom?.toFixed(2) ?? "unmeasured"} Å · Target alignment: ${data.target_alignment_rmsd_angstrom.toFixed(2)} Å · Intended-site contacts: ${m.hotspot_hits?.length ?? "unmeasured"} · ipTM: ${data.confidence.iptm?.toFixed(3) ?? "unmeasured"}`;
      el("proteinExplanation").textContent = data.interpretation;
      el("proteinDownloads").replaceChildren();
      for (const [label, url] of Object.entries(data.artifacts)) {
        const a = document.createElement("a");
        a.href = url;
        a.textContent = "Download " + label + " coordinates";
        a.target = "_blank";
        el("proteinDownloads").append(a, document.createTextNode(" · "));
      }
      ax = -0.25;
      ay = 0.5;
      zoom = 1;
      dialog.showModal();
      draw();
    } catch (error) {
      notice(error);
    }
  });
});
