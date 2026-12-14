// Asks the server (app/server.py) for a structure and draws it with 3Dmol.js.

const form = document.getElementById("load-form");
const input = document.getElementById("pdb-id");
const button = form.querySelector("button");
const statusLine = document.getElementById("status");
const viewer = $3Dmol.createViewer("viewer", { backgroundColor: "white" });

function setStatus(text, isError = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle("error", isError);
}

let currentId = null;

let model = null;

function show(structure) {
  viewer.clear();
  clearSelection();
  model = viewer.addModel(structure.data, structure.format);
  // Protein as a rainbow cartoon, ligands as sticks, waters hidden.
  viewer.setStyle({}, { cartoon: { color: "spectrum" } });
  viewer.setStyle({ hetflag: true, not: { resn: ["HOH", "WAT"] } }, { stick: { colorscheme: "greenCarbon" } });
  viewer.zoomTo();
  viewer.render();
  makeClickable();
}

const NO_SERVER =
  "Can't reach the app server. Start it from the repo root with `python3 app/server.py`, then open http://localhost:8000.";

async function load(pdbId) {
  if (location.protocol === "file:") return setStatus(NO_SERVER, true);
  button.disabled = true;
  setStatus(`Loading ${pdbId}…`);
  try {
    let resp;
    try {
      resp = await fetch(`/api/structure/${encodeURIComponent(pdbId)}`);
    } catch {
      throw new Error(NO_SERVER); // network error: the server isn't running
    }
    const body = await resp.json();
    if (!resp.ok) throw new Error(body.error || `HTTP ${resp.status}`);
    show(body);
    currentId = body.id;
    if (typeof refreshRunButton === "function") refreshRunButton();
    setStatus(body.title ? `${body.id}: ${body.title}` : body.id);
    history.replaceState(null, "", `?id=${body.id}${location.hash}`);
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    button.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  load(input.value.trim().toUpperCase());
});

// Open a structure straight from the URL, e.g. http://localhost:8000/?id=6HVI
const initial = new URLSearchParams(location.search).get("id");
if (location.protocol === "file:") {
  setStatus(NO_SERVER, true);
} else if (initial) {
  input.value = initial.toUpperCase();
  load(input.value);
}

// Tabs: Protein prep (the viewer) and Ligand prep. The open tab is kept in the URL hash.
const tabs = document.querySelectorAll(".tab");

function showTab(name) {
  for (const tab of tabs) {
    const selected = tab.id === `tab-${name}`;
    tab.setAttribute("aria-selected", String(selected));
    document.getElementById(tab.getAttribute("aria-controls")).hidden = !selected;
  }
  if (name === "protein") {
    viewer.resize(); // the canvas has no size while its panel is hidden
    viewer.render();
  }
}

for (const tab of tabs) {
  tab.addEventListener("click", () => {
    const name = tab.id.replace("tab-", "");
    history.replaceState(null, "", `${location.search}#${name}`);
    showTab(name);
  });
}

showTab(location.hash === "#ligand" ? "ligand" : "protein");

// --- Protein prep settings -------------------------------------------------
// Nothing here runs an engine yet; it collects the inputs a prep run will take.

const engineRadios = document.querySelectorAll('input[name="engine"]');
const ffSelect = document.getElementById("ff");
const targets = document.querySelectorAll(".target");
const ffWarn = document.getElementById("ff-warn");
const phNote = document.getElementById("ph-note");

// Both engines end at a protonated structure, but pH reaches that structure by a
// different route: H++ takes it directly, while PROPKA's pKa values are
// pH-independent and the pH is applied when those values are turned into states.
const PH_NOTE = {
  propka: "PROPKA's pKa values don't depend on pH; this pH is applied when they're turned into residue states.",
  hpp: "Sent to H++, which assigns states at this pH.",
};

function showEngineOptions() {
  const engine = document.querySelector('input[name="engine"]:checked').value;
  for (const box of document.querySelectorAll("fieldset[data-engine]")) {
    box.hidden = box.dataset.engine !== engine;
  }
  phNote.textContent = PH_NOTE[engine];
}

// A CHARMM force field written for Amber-family targets (or the reverse) means a
// conversion step, so say so rather than letting it look like a direct export.
function checkForceField() {
  const charmmFF = ffSelect.value === "charmm36m";
  const picked = [...targets].filter((t) => t.checked).map((t) => t.value);
  const amberish = picked.some((t) => t === "amber" || t === "gromacs" || t === "openmm");
  let message = "";
  if (!picked.length) {
    message = "Pick at least one output format.";
  } else if (charmmFF && amberish) {
    message = "CHARMM36m for an Amber-family target needs a parameter conversion step.";
  } else if (!charmmFF && picked.includes("charmm")) {
    message = "An Amber force field for CHARMM output needs a parameter conversion step.";
  }
  ffWarn.textContent = message;
  ffWarn.hidden = !message;
}

for (const radio of engineRadios) radio.addEventListener("change", showEngineOptions);
ffSelect.addEventListener("change", checkForceField);
for (const target of targets) target.addEventListener("change", checkForceField);

showEngineOptions();
checkForceField();

// The viewer canvas doesn't follow its container on its own.
addEventListener("resize", () => {
  viewer.resize();
  viewer.render();
});

// --- Running the protonation stage ----------------------------------------

const runButton = document.getElementById("run-protonation");
const runNote = document.getElementById("run-note");
const results = document.getElementById("results");
const resultsSummary = document.getElementById("results-summary");
const tableBody = document.querySelector("#pka-table tbody");

function currentEngine() {
  return document.querySelector('input[name="engine"]:checked').value;
}

function refreshRunButton() {
  const engine = currentEngine();
  if (!currentId) {
    runButton.disabled = true;
    runNote.textContent = "Load a structure first.";
  } else if (engine !== "propka") {
    runButton.disabled = true;
    runNote.textContent = "Only PROPKA is wired up so far.";
  } else {
    runButton.disabled = false;
    runNote.textContent = `Runs PROPKA, then PDB2PQR to place hydrogens on ${currentId}.`;
  }
}

let prepared = { pdb: null, pqr: null, id: null, ph: null };

function download(text, filename) {
  const url = URL.createObjectURL(new Blob([text], { type: "chemical/x-pdb" }));
  const link = Object.assign(document.createElement("a"), { href: url, download: filename });
  link.click();
  URL.revokeObjectURL(url);
}

function showResults(body) {
  prepared = { pdb: body.structure, pqr: body.pqr, id: body.id, ph: body.ph };
  const pdbButton = document.getElementById("dl-pdb");
  const pqrButton = document.getElementById("dl-pqr");
  pdbButton.disabled = !body.structure;
  pqrButton.disabled = !body.pqr;
  const note = document.getElementById("downloads-note");
  if (!body.structure) {
    note.textContent = "No structure was written; see the message above.";
  } else if (body.droppedLigands && body.droppedLigands.length) {
    // The PDB keeps them, the PQR doesn't: say so rather than let it pass.
    note.textContent =
      `${body.forceField} charges and radii, hydrogens placed at pH ${body.ph}. ` +
      `The PQR has protein only: ${body.droppedLigands.join(", ")} need a MOL2 to parametrize.`;
    note.classList.add("warn");
  } else {
    note.textContent = `${body.forceField} charges and radii, hydrogens placed at pH ${body.ph}.`;
    note.classList.remove("warn");
  }

  const borderline = body.groups.filter((g) => g.borderline);
  resultsSummary.textContent =
    `${body.groups.length} titratable groups at pH ${body.ph}` +
    (borderline.length ? `. ${borderline.length} within 1 pH unit of the target: check these by hand.` : ".");

  tableBody.replaceChildren();
  for (const group of body.groups) {
    const row = tableBody.insertRow();
    row.className = group.borderline ? "borderline" : "";
    row.tabIndex = 0;
    row.addEventListener("click", () => focusResidue(group.chain, group.resNum));
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        focusResidue(group.chain, group.resNum);
      }
    });
    row.insertCell().textContent = `${group.resName} ${group.resNum} ${group.chain}`;
    row.insertCell().textContent = group.pka.toFixed(2);
    // How far the environment moved this pKa off the model-compound value.
    row.insertCell().textContent = (group.shift > 0 ? "+" : "") + group.shift.toFixed(2);
    row.insertCell().textContent = group.state;
  }
  results.hidden = false;
}

async function runProtonation() {
  runButton.disabled = true;
  setStatus(`Protonating ${currentId} with PROPKA…`);
  try {
    const resp = await fetch("/api/protonate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: currentId,
        engine: currentEngine(),
        ph: parseFloat(document.getElementById("ph").value),
        keepProtons: document.getElementById("propka-keep-protons").checked,
        includeHetatm: document.getElementById("propka-hetatm").checked,
        forceField: ffSelect.value,
      }),
    });
    const body = await resp.json();
    if (!resp.ok) throw new Error(body.error || `HTTP ${resp.status}`);
    showResults(body);
    if (body.structure) {
      // Show the protonated structure in place of the downloaded one.
      show({ data: body.structure, format: "pdb" });
      setStatus(`${body.id}: protonated at pH ${body.ph} (${body.forceField})`);
    } else {
      setStatus(`${body.id}: pKa values only. ${body.warning || ""}`.trim(), true);
    }
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    refreshRunButton();
  }
}

runButton.addEventListener("click", runProtonation);
for (const radio of engineRadios) radio.addEventListener("change", refreshRunButton);
refreshRunButton();

// --- Picking residues in the viewer ---------------------------------------
// Click a residue (or a pKa row) to zoom to it and see its hydrogen bonds.

const selectionInfo = document.getElementById("selection-info");
const resetViewButton = document.getElementById("reset-view");

// Heavy-atom H-bond criteria. Donor/acceptor distance, in angstroms: closer
// than ~2.4 is a clash, past ~3.5 is too far to count.
const HBOND_MIN = 2.4;
const HBOND_MAX = 3.5;
const POLAR = new Set(["N", "O", "S"]);

let selected = null;
let hoverLabel = null;

function clearSelection() {
  selected = null;
  viewer.removeAllShapes();
  viewer.removeAllLabels();
  hoverLabel = null;
  if (selectionInfo) selectionInfo.textContent = "Click a residue to inspect it.";
}

function residueKey(atom) {
  return `${atom.chain || "A"}:${atom.resi}`;
}

function distance(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
}

// Polar contacts between the picked residue and the rest of the structure.
// This is geometry only: no angle test, so read them as candidates.
function hydrogenBonds(atoms, chain, resi) {
  const mine = atoms.filter((a) => a.resi === resi && (a.chain || "A") === chain && POLAR.has(a.elem));
  // Skip the residue itself and its sequence neighbours: those contacts are
  // just the backbone of the next residue along, not hydrogen bonds.
  const others = atoms.filter((a) =>
    POLAR.has(a.elem) && !((a.chain || "A") === chain && Math.abs(a.resi - resi) <= 1));
  const bonds = [];
  for (const from of mine) {
    for (const to of others) {
      const d = distance(from, to);
      if (d >= HBOND_MIN && d <= HBOND_MAX) bonds.push({ from, to, d });
    }
  }
  return bonds.sort((a, b) => a.d - b.d);
}

function focusResidue(chain, resi) {
  if (!model) return;
  viewer.removeAllShapes();
  viewer.removeAllLabels();
  hoverLabel = null;

  const selection = { chain, resi };
  // Redraw the base styles so the previous pick goes back to normal.
  viewer.setStyle({}, { cartoon: { color: "spectrum" } });
  viewer.setStyle({ hetflag: true, not: { resn: ["HOH", "WAT"] } }, { stick: { colorscheme: "greenCarbon" } });
  viewer.addStyle(selection, { stick: { colorscheme: "yellowCarbon", radius: 0.2 } });

  const atoms = viewer.selectedAtoms({});
  const picked = atoms.find((a) => a.resi === resi && (a.chain || "A") === chain);
  const bonds = hydrogenBonds(atoms, chain, resi);

  for (const bond of bonds) {
    viewer.addCylinder({
      start: { x: bond.from.x, y: bond.from.y, z: bond.from.z },
      end: { x: bond.to.x, y: bond.to.y, z: bond.to.z },
      radius: 0.05, dashed: true, fromCap: 1, toCap: 1, color: "magenta",
    });
    viewer.addLabel(bond.d.toFixed(2), {
      position: {
        x: (bond.from.x + bond.to.x) / 2,
        y: (bond.from.y + bond.to.y) / 2,
        z: (bond.from.z + bond.to.z) / 2,
      },
      fontSize: 10, backgroundOpacity: 0.6, backgroundColor: "black", fontColor: "white",
    });
    // Show the partner residue so the network is readable, not just lines.
    viewer.addStyle({ chain: bond.to.chain || "A", resi: bond.to.resi },
                    { stick: { colorscheme: "cyanCarbon", radius: 0.12 } });
  }

  viewer.zoomTo(selection);
  viewer.render();

  selected = { chain, resi };
  const name = picked ? picked.resn : "?";
  const partners = [...new Set(bonds.map((b) => `${b.to.resn} ${b.to.resi}`))];
  selectionInfo.textContent = partners.length
    ? `${name} ${resi} ${chain} — ${bonds.length} polar contacts: ${partners.slice(0, 6).join(", ")}`
    : `${name} ${resi} ${chain} — no polar contacts within ${HBOND_MAX} Å`;
}

function makeClickable() {
  viewer.setClickable({}, true, (atom) => focusResidue(atom.chain || "A", atom.resi));
  viewer.setHoverable({}, true,
    (atom) => {
      if (hoverLabel) viewer.removeLabel(hoverLabel);
      hoverLabel = viewer.addLabel(`${atom.resn} ${atom.resi}${atom.chain ? " " + atom.chain : ""}`, {
        position: atom, fontSize: 11, backgroundOpacity: 0.7, inFront: true,
      });
      viewer.render();
    },
    () => {
      if (hoverLabel) viewer.removeLabel(hoverLabel);
      hoverLabel = null;
      viewer.render();
    });
}

resetViewButton.addEventListener("click", () => {
  if (!model) return;
  clearSelection();
  viewer.setStyle({}, { cartoon: { color: "spectrum" } });
  viewer.setStyle({ hetflag: true, not: { resn: ["HOH", "WAT"] } }, { stick: { colorscheme: "greenCarbon" } });
  viewer.zoomTo();
  viewer.render();
});

document.getElementById("dl-pdb").addEventListener("click", () => {
  if (prepared.pdb) download(prepared.pdb, `${prepared.id}_pH${prepared.ph}.pdb`);
});
document.getElementById("dl-pqr").addEventListener("click", () => {
  if (prepared.pqr) download(prepared.pqr, `${prepared.id}_pH${prepared.ph}.pqr`);
});
