(() => {
  const byId = id => document.getElementById(id);
  const tab = byId("tab-ligand");
  const ligand = byId("ligand-id");
  const state = byId("ligand-state");
  const method = byId("ligand-method");
  const forcefield = byId("ligand-forcefield");
  const run = byId("ligand-run");
  const results = byId("ligand-results");
  const drawing = byId("ligand-drawing");
  const viewerNode = byId("ligand-viewer");
  const button2d = byId("ligand-2d");
  const button3d = byId("ligand-3d");
  const download = byId("ligand-download");
  let catalog, viewer, preview, selection, ready = false, busy = false, renderId = 0, mode = "2d";
  const starting = () => catalog.find(item => item.id === state.value);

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
    byId("ligand-method-note").textContent = isDimorphite
      ? "Enumerates candidate states over the selected pH interval."
      : "Returns site-specific pKa predictions. A site can gain or lose a proton.";
    [ligand, state, method].forEach(element => { element.disabled = busy; });
    run.disabled = busy || !ready || !starting()?.neutral;
    run.title = ready && !starting()?.neutral ? "Select a neutral starting state to run predictions." : "";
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

  async function display(smiles, site = null) {
    selection = {smiles, site};
    const id = ++renderId;
    preview = null;
    download.disabled = button3d.disabled = true;
    drawing.hidden = viewerNode.hidden = true;
    byId("ligand-charge").textContent = "";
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
      view(mode);
    } catch (error) {
      if (id === renderId) byId("ligand-geometry").textContent = error.message;
    }
  }

  function selectState() {
    results.replaceChildren();
    status(starting().neutral ? "" : "Comparison structure. Choose a neutral state to run a predictor.");
    controls();
    display(starting().smiles);
  }

  function selectLigand() {
    state.replaceChildren(...catalog.filter(item => item.ligand === ligand.value)
      .map(item => new Option(item.label, item.id)));
    selectState();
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

  run.addEventListener("click", async () => {
    busy = true;
    controls();
    results.replaceChildren();
    const selected = starting();
    status(method.value === "qupkake" ? "Running QupKake. This can take a minute." : "Running Dimorphite-DL…");
    try {
      const body = await request({action: "predict", state: selected.id, method: method.value,
        low: Number(byId("ligand-ph-min").value), high: Number(byId("ligand-ph-max").value)});
      if (body.variants) {
        status(`${body.variants.length} candidate states. Select one to inspect it.`);
        body.variants.forEach((candidate, index) =>
          resultButton(`Candidate ${index + 1} · charge ${candidate.charge}`, () => display(candidate.smiles)));
      } else {
        status(body.sites.length ? `${body.sites.length} site predictions. Select a row to highlight the atom.`
          : "QupKake returned no sites.");
        body.sites.forEach(site => {
          const change = site.type === "acidic" ? "loses H" : "gains H";
          resultButton(`${site.element}${site.site} · ${change} · pKa ${site.pka.toFixed(2)}`,
            () => display(selected.smiles, site.site));
        });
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
    if (ready) { if (mode === "3d") viewer?.resize(); return; }
    if (busy) return;
    busy = true;
    try {
      catalog = await request();
      ligand.replaceChildren(...[...new Set(catalog.map(item => item.ligand))].map(id => new Option(id, id)));
      ready = true;
      selectLigand();
    } catch (error) {
      status(error.message, true);
    } finally {
      busy = false;
      controls();
    }
  }

  ligand.addEventListener("change", selectLigand);
  state.addEventListener("change", selectState);
  method.addEventListener("change", () => { results.replaceChildren(); status(""); controls(); });
  forcefield.addEventListener("change", () => { if (selection) display(selection.smiles, selection.site); });
  button2d.addEventListener("click", () => view("2d"));
  button3d.addEventListener("click", () => view("3d"));
  download.addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([preview.sdf], {type: "chemical/x-mdl-sdfile"}));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = starting().id + "-preview.sdf";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  tab.addEventListener("click", load);
  if (!byId("panel-ligand").hidden) load();
})();
