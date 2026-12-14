(() => {
  const get = id => document.getElementById(id);
  const fields = [get("dock-c1"), get("dock-c2")];
  const tab = get("tab-docking");
  const run = get("dock-run");
  const prepButton = get("dock-prepare");
  const overlay = get("dock-overlay");
  let viewer, referenceModel, dockJob, selected, dockBusy = false, prepBusy = false, selectionToken = 0;

  function message(id, text, error = false) {
    const node = get(id);
    node.textContent = text;
    node.dataset.error = error;
  }

  async function request(route, data) {
    const response = await fetch(route, data ? {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
    } : {cache: "no-store"});
    const body = await response.json();
    if (!response.ok || body.status === "error") throw new Error(body.error || body.message);
    return body;
  }

  async function job(data, statusId) {
    const {job: id} = await request("/api/docking", data);
    while (true) {
      const result = await request(`/api/docking/${id}`);
      if (result.status === "done") return {id, result};
      message(statusId, result.message || "Working…");
      await new Promise(resolve => setTimeout(resolve, 1400));
    }
  }

  function artifact(id, pose, filename) {
    return `/api/docking/${id}/${pose}/${filename}`;
  }

  function download(container, id, pose, filename, label = filename) {
    const link = document.createElement("a");
    link.href = artifact(id, pose, filename);
    link.download = filename;
    link.textContent = label;
    container.append(link);
  }

  function controls() {
    run.disabled = dockBusy || prepBusy;
    prepButton.disabled = prepBusy || dockBusy || !selected;
  }

  async function select(pose, button) {
    selected = pose;
    const token = ++selectionToken;
    get("dock-pose-rows").querySelectorAll("button").forEach(item =>
      item.setAttribute("aria-pressed", String(item === button)));
    const quality = pose.clashes ? `${pose.clashes} severe overlaps · inspect before simulation`
      : "No heavy-atom overlaps below 2 Å";
    const support = pose.template_supported ? " · matches co-crystal scaffold" : " · co-crystal agreement is limited";
    const disagreement = pose.method_rmsd > 2.5 ? " · methods disagree" : "";
    message("dock-selection", `Candidate ${pose.candidate} · ${pose.receptor} · ${pose.approach} · ${quality}${support}${disagreement}`);
    get("dock-overlay-label").hidden = true;
    referenceModel = null;
    const files = get("dock-files");
    files.replaceChildren();
    files.hidden = get("dock-export").hidden = false;
    get("dock-prep-files").replaceChildren();
    message("dock-prep-status", "");
    download(files, dockJob, pose.pose, "ligand.sdf", "Ligand SDF");
    download(files, dockJob, pose.pose, "ligand.pdb", "Ligand PDB");
    download(files, dockJob, pose.pose, "ligand.mol2", "Ligand MOL2 (coordinates)");
    download(files, dockJob, pose.pose, "complex.pdb", "Complex PDB");
    download(files, dockJob, pose.pose, "receptor.pdb", "Receptor PDB");
    download(files, dockJob, pose.pose, "reference.sdf", "Co-crystal SDF");
    download(files, dockJob, pose.pose, "vina.log", "Vina log");
    download(files, dockJob, pose.pose, "pose.json", "Pose metrics");
    controls();
    if (!window.$3Dmol) return;
    try {
      const responses = await Promise.all(["receptor.pdb", "ligand.sdf", "reference.sdf"].map(name =>
        fetch(artifact(dockJob, pose.pose, name))));
      if (responses.some(response => !response.ok)) throw new Error("Could not load the pose viewer.");
      const [protein, ligand, reference] = await Promise.all(responses.map(response => response.text()));
      if (token !== selectionToken) return;
      viewer ||= window.$3Dmol.createViewer(get("dock-viewer"), {backgroundColor: "white"});
      viewer.removeAllModels();
      const receptorModel = viewer.addModel(protein, "pdb");
      const ligandModel = viewer.addModel(ligand, "sdf");
      receptorModel.setStyle({}, {cartoon: {color: "#8294a8", opacity: 0.86}});
      referenceModel = viewer.addModel(reference, "sdf");
      referenceModel.setStyle({}, overlay.checked ? {stick: {colorscheme: "cyanCarbon", radius: 0.12}} : {});
      get("dock-overlay-label").hidden = false;
      ligandModel.setStyle({}, {stick: {colorscheme: "orangeCarbon", radius: 0.18}});
      viewer.resize();
      viewer.zoomTo({model: ligandModel}, 0);
      viewer.zoom(0.72);
      viewer.render();
    } catch (error) {
      if (token === selectionToken) message("dock-selection", error.message, true);
    }
  }

  run.addEventListener("click", async () => {
    const candidates = fields.map(field => field.value.trim()).filter(Boolean);
    const receptors = [...document.querySelectorAll('input[name="dock-receptor"]:checked')].map(box => box.value);
    if (!candidates.length || !receptors.length) {
      message("dock-status", "Enter a SMILES and select a receptor.", true);
      return;
    }
    dockBusy = true;
    selected = null;
    selectionToken++;
    viewer?.removeAllModels();
    viewer?.render();
    controls();
    get("dock-results").hidden = get("dock-files").hidden = get("dock-export").hidden = get("dock-overlay-label").hidden = true;
    message("dock-selection", "Waiting for docking results…");
    message("dock-status", "Starting docking…");
    try {
      const {id, result} = await job({action: "dock", candidates, receptors,
        method: get("dock-method").value}, "dock-status");
      dockJob = id;
      const rows = get("dock-pose-rows");
      rows.replaceChildren();
      for (const pose of result.poses) {
        const row = rows.insertRow();
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = `C${pose.candidate} #${pose.rank} · ${pose.receptor} · ${pose.approach}`;
        button.setAttribute("aria-pressed", "false");
        button.addEventListener("click", () => select(pose, button));
        row.insertCell().append(button);
        for (const metric of [
          pose.score?.toFixed(2) ?? "—", pose.clashes, pose.contacts,
          pose.core_atoms ? `${pose.core_atoms} / ${pose.core_rmsd?.toFixed(2) ?? "—"}` : "—",
          pose.method_rmsd?.toFixed(2) ?? "—",
        ]) row.insertCell().textContent = metric;
      }
      get("dock-results").hidden = false;
      get("dock-warnings").textContent = result.warnings.join(" ");
      message("dock-status", `${result.poses.length} representative ${result.poses.length === 1 ? "pose" : "poses"}. Compare the top-ranked pose for each candidate.`);
      rows.querySelector("button")?.click();
    } catch (error) {
      message("dock-status", error.message, true);
    } finally {
      dockBusy = false;
      controls();
    }
  });

  prepButton.addEventListener("click", async () => {
    if (!selected) return;
    const parent = selected;
    const token = selectionToken;
    prepBusy = true;
    controls();
    const files = get("dock-prep-files");
    files.replaceChildren();
    message("dock-prep-status", "Starting parameterization…");
    try {
      const {id, result} = await job({action: "prepare", job: dockJob, pose: parent.pose,
        charge_method: get("dock-charge").value}, "dock-prep-status");
      if (token !== selectionToken) return;
      message("dock-prep-status", `OpenMM loaded the ${result.atoms.toLocaleString()}-atom system and checked the relaxed coordinates.`);
      for (const [name, label] of [["simulation.zip", "Download simulation bundle"],
        ["ligand.mol2", "GAFF2 MOL2"], ["ligand.frcmod", "Ligand FRCMOD"],
        ["complex.prmtop", "Amber topology"], ["complex_relaxed.rst7", "Relaxed Amber coordinates"]]) {
        download(files, id, result.pose, name, label);
      }
    } catch (error) {
      if (token === selectionToken) message("dock-prep-status", error.message, true);
    } finally {
      prepBusy = false;
      controls();
    }
  });

  overlay.addEventListener("change", () => {
    if (!referenceModel) return;
    referenceModel.setStyle({}, overlay.checked ? {stick: {colorscheme: "cyanCarbon", radius: 0.12}} : {});
    viewer.render();
  });
  tab.addEventListener("click", () => viewer?.resize());
  window.addEventListener("ligand-for-docking", event => {
    tab.click();
    const value = event.detail;
    if (fields.some(field => field.value.trim() === value)) {
      message("dock-status", "That ligand is already in the candidate list.");
      return;
    }
    const field = fields.find(item => !item.value.trim());
    if (!field) {
      message("dock-status", "Both candidate fields are in use. Clear one to add another.", true);
      return;
    }
    field.value = value;
    message("dock-status", "Ligand added. Choose receptors and run docking.");
  });
})();
