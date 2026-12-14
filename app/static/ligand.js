(() => {
  const byId = id => document.getElementById(id);
  const tab = byId("tab-ligand");
  const input = byId("ligand-input");
  const example = byId("ligand-example");
  const previewInput = byId("ligand-preview-input");
  const method = byId("ligand-method");
  const forcefield = byId("ligand-forcefield");
  const targetPh = byId("ligand-target-ph");
  const run = byId("ligand-run");
  const results = byId("ligand-results");
  const drawing = byId("ligand-drawing");
  const viewerNode = byId("ligand-viewer");
  const button2d = byId("ligand-2d");
  const button3d = byId("ligand-3d");
  const download = byId("ligand-download");
  const sendDocking = byId("ligand-send-docking");
  const changedState = byId("ligand-changed-state");
  let viewer, preview, selection, examplesRequested = false, busy = false, renderId = 0, mode = "2d";
  let siteRows = [];
  const inputSmiles = () => input.value.trim();

  async function request(payload) {
    const response = await fetch("/api/ligands", payload ? {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
    } : {});
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || "The ligand request failed.");
    return body;
  }

  function status(message, error = false) {
    const element = byId("ligand-status");
    element.textContent = message;
    element.dataset.error = error;
  }

  function controls() {
    const isDimorphite = method.value === "dimorphite";
    byId("ligand-ph").hidden = !isDimorphite;
    byId("ligand-target-ph-field").hidden = isDimorphite;
    byId("ligand-method-note").textContent = isDimorphite
      ? "Enumerates candidate states over the selected pH interval."
      : "Uses target pH to estimate proton gain or loss at each site in isolation. The percentages are not whole-molecule populations.";
    [input, example, method].forEach(element => { element.disabled = busy; });
    run.disabled = previewInput.disabled = busy || !inputSmiles();
  }

  function view(nextMode) {
    if (nextMode === "3d" && (!preview?.sdf || !window.$3Dmol)) nextMode = "2d";
    mode = nextMode;
    drawing.hidden = mode !== "2d" || !preview;
    viewerNode.hidden = mode !== "3d";
    button2d.setAttribute("aria-pressed", mode === "2d");
    button3d.setAttribute("aria-pressed", mode === "3d");
    if (mode === "3d") {
      viewer ||= window.$3Dmol.createViewer(viewerNode, {backgroundColor: "white"});
      viewer.removeAllModels();
      viewer.addModel(preview.sdf, "sdf");
      viewer.setStyle({}, {stick: {radius: 0.16}});
      if (selection.site !== null) {
        viewer.setStyle({index: selection.site}, {stick: {radius: 0.19}, sphere: {scale: 0.30, color: "#e88035"}});
      }
      viewer.resize();
      viewer.zoomTo();
      viewer.render();
    }
  }

  function clearPreview() {
    renderId++;
    selection = preview = null;
    download.disabled = sendDocking.disabled = button3d.disabled = true;
    drawing.hidden = viewerNode.hidden = true;
    byId("ligand-smiles").textContent = "";
    byId("ligand-charge").textContent = "";
    byId("ligand-geometry").textContent = "";
  }

  async function display(smiles, site = null) {
    clearPreview();
    const id = renderId;
    selection = {smiles, site};
    byId("ligand-smiles").textContent = smiles;
    byId("ligand-geometry").textContent = "Preparing structure…";
    try {
      const body = await request({action: "preview", smiles, site, forcefield: forcefield.value});
      if (id !== renderId) return;
      preview = body;
      drawing.src = "data:image/png;base64," + body.image;
      byId("ligand-charge").textContent = `Formal charge ${body.charge > 0 ? "+" : ""}${body.charge}`;
      byId("ligand-geometry").textContent = body.geometry;
      button3d.disabled = !body.sdf || !window.$3Dmol;
      download.disabled = !body.sdf;
      sendDocking.disabled = false;
      view(mode);
    } catch (error) {
      if (id === renderId) byId("ligand-geometry").textContent = error.message;
    }
  }

  function clearResults() {
    siteRows = [];
    changedState.hidden = true;
    results.replaceChildren();
  }

  function inputChanged() {
    clearResults();
    clearPreview();
    status("");
    controls();
  }

  function resultButton(label, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => {
      results.querySelectorAll("button").forEach(item => item.setAttribute("aria-pressed", item === button));
      onClick();
    });
    results.append(button);
    return button;
  }

  function updateSiteLabels() {
    if (!siteRows.length) return;
    const validPh = targetPh.validity.valid;
    const ph = targetPh.valueAsNumber;
    siteRows.forEach(({button, site}) => {
      const acidic = site.type === "acidic";
      const change = acidic ? "loses H" : "gains H";
      const delta = acidic ? site.pka - ph : ph - site.pka;
      const percent = 100 / (1 + 10 ** delta);
      const fraction = percent < 1 ? "<1%" : percent > 99 ? ">99%" : `≈${Math.round(percent)}%`;
      button.textContent = `${site.element}${site.site} · ${change} · pKa ${site.pka.toFixed(2)}`
        + (validPh ? ` · ${fraction}` : "");
    });
    status(validPh ? `${siteRows.length} site predictions at pH ${ph}. Select a site to highlight it.`
      : "Enter a target pH from 0 to 14 to estimate proton gain or loss.");
  }

  run.addEventListener("click", async () => {
    if (method.value === "qupkake" && !targetPh.reportValidity()) return;
    busy = true;
    controls();
    clearResults();
    const smiles = inputSmiles();
    display(smiles);
    status(method.value === "qupkake" ? "Running QupKake. This can take a minute." : "Running Dimorphite-DL…");
    try {
      const body = await request({action: "predict", smiles, method: method.value,
        low: Number(byId("ligand-ph-min").value), high: Number(byId("ligand-ph-max").value)});
      if (body.variants) {
        status(body.total > body.variants.length
          ? `Showing ${body.variants.length} of ${body.total} states. Input-like states are shown first; this is not a pKa ranking.`
          : `${body.variants.length} candidate ${body.variants.length === 1 ? "state" : "states"}. Select one to inspect it.`);
        body.variants.forEach((candidate, index) =>
          resultButton(`Candidate ${index + 1} · charge ${candidate.charge}`, () => display(candidate.smiles)));
      } else {
        siteRows = body.sites.map(site => ({
          site, button: resultButton("", () => {
            changedState.hidden = !site.changed_smiles;
            changedState.textContent = site.type === "acidic" ? "Preview deprotonated state" : "Preview protonated state";
            changedState.onclick = () => display(site.changed_smiles);
            display(smiles, site.site);
          })
        }));
        if (siteRows.length) updateSiteLabels();
        else status("QupKake returned no sites.");
      }
      results.querySelector("button")?.click();
    } catch (error) {
      status(error.message, true);
    } finally {
      busy = false;
      controls();
    }
  });

  async function load() {
    if (mode === "3d") viewer?.resize();
    if (examplesRequested) return;
    examplesRequested = true;
    try {
      const catalog = await request();
      const baseSmiles = new Map();
      for (const item of catalog) {
        if (!baseSmiles.has(item.ligand)) baseSmiles.set(item.ligand, item.smiles);
      }
      example.append(...[...baseSmiles.values()].map(smiles => new Option(smiles, smiles)));
    } catch (error) {
      if (!inputSmiles()) status("Examples could not be loaded. You can still enter a SMILES.", true);
    }
  }

  input.addEventListener("input", () => {
    example.value = "";
    inputChanged();
  });
  example.addEventListener("change", () => {
    if (!example.value) return;
    input.value = example.value;
    inputChanged();
    display(inputSmiles());
  });
  previewInput.addEventListener("click", () => display(inputSmiles()));
  method.addEventListener("change", () => { clearResults(); status(""); controls(); });
  targetPh.addEventListener("input", updateSiteLabels);
  forcefield.addEventListener("change", () => { if (selection) display(selection.smiles, selection.site); });
  button2d.addEventListener("click", () => view("2d"));
  button3d.addEventListener("click", () => view("3d"));
  download.addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([preview.sdf], {type: "chemical/x-mdl-sdfile"}));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "ligand-preview.sdf";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  sendDocking.addEventListener("click", () => {
    if (selection) window.dispatchEvent(new CustomEvent("ligand-for-docking", {detail: selection.smiles}));
  });
  controls();
  tab.addEventListener("click", load);
  if (!byId("panel-ligand").hidden) load();
})();
