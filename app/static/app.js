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
// What the next stage runs on: the deposited file until a stage rewrites it.
let working = null;

let model = null;
// Hydrogens are only worth drawing once a structure has been protonated.
let showHydrogens = false;

// Cartoon colours by secondary structure, as the RCSB viewer draws them.
const SS_COLORS = { h: "#e8503a", s: "#efc93d", c: "#9aa4ae" };

// Styles the current pick adds on top of the base ones, kept so a hover can be
// painted and wiped without recomputing the whole neighbourhood.
let selectionStyles = [];

function noHydrogens(selection) {
  if (showHydrogens) return selection;
  const not = { ...(selection.not || {}), elem: "H" };
  return { ...selection, not };
}

function baseStyles() {
  viewer.setStyle({}, { cartoon: { colorfunc: (atom) => SS_COLORS[atom.ss] || SS_COLORS.c } });
  viewer.setStyle(noHydrogens({ hetflag: true, not: { resn: ["HOH", "WAT"] } }),
                  { stick: { colorscheme: "greenCarbon" } });
}

// Base styles, then the pick, then the hovered residue on top.
function paint(hovered) {
  baseStyles();
  for (const { selection, style } of selectionStyles) viewer.addStyle(selection, style);
  if (hovered) viewer.addStyle(noHydrogens(hovered), HOVER_STYLE);
  viewer.render();
}

function resetView() {
  clearSelection();
  baseStyles();
  viewer.zoomTo();
  viewer.render();
}

function show(structure) {
  viewer.clear();
  clearSelection();
  // keepH: 3Dmol drops hydrogens from PDB files unless asked not to, which
  // would throw away everything the protonation step just added.
  model = viewer.addModel(structure.data, structure.format, { keepH: true });
  // Protein coloured by secondary structure, ligands as sticks, waters hidden.
  baseStyles();
  // Mark atoms clickable before rendering: the flags only reach the renderer
  // on the next draw, so hover and click stay dead if this comes after it.
  makeClickable();
  viewer.zoomTo();
  viewer.render();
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
    working = body.format === "pdb" ? body.data : null;
    if (typeof refreshRunButton === "function") refreshRunButton();
    if (typeof refreshCleanupButton === "function") refreshCleanupButton();
    if (typeof resetStages === "function") resetStages();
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

// The prep tabs retain the selection in the URL hash. The open tab is kept in the URL hash.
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

const initialTab = location.hash.slice(1);
showTab(["protein", "ligand", "docking"].includes(initialTab) ? initialTab : "protein");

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
  } else if (!stageCard("cleanup").hasAttribute("data-done")) {
    runButton.disabled = true;
    runNote.textContent = "Resolve conformers first.";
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

// Stage 1's settings. Stage 2 sends them too, to re-protonate what it rebuilds.
function protonationSettings() {
  return {
    engine: currentEngine(),
    ph: parseFloat(document.getElementById("ph").value),
    keepProtons: document.getElementById("propka-keep-protons").checked,
    includeHetatm: document.getElementById("propka-hetatm").checked,
    forceField: ffSelect.value,
  };
}

async function runProtonation() {
  runButton.disabled = true;
  setStatus(`Protonating ${currentId} with PROPKA…`);
  try {
    const resp = await fetch("/api/protonate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: currentId, pdb: working, ...protonationSettings() }),
    });
    const body = await resp.json();
    showCommand("prot-command", body.command);
    if (!resp.ok) {
      showFailure("prot-error", body.detail);
      throw new Error(body.error || `HTTP ${resp.status}`);
    }
    // PDB2PQR can fail while PROPKA still returns pKa values; show what it said.
    showFailure("prot-error", body.warningDetail, Boolean(body.warningDetail));
    showResults(body);
    if (body.structure) {
      // The prepared structure has hydrogens; the deposited one usually doesn't.
      showHydrogens = document.getElementById("show-hydrogens").checked;
      document.getElementById("hydrogens-toggle").hidden = false;
      // Show the protonated structure in place of the downloaded one.
      show({ data: body.structure, format: "pdb" });
      setStatus(`${body.id}: protonated at pH ${body.ph} (${body.forceField})`);
      completeStage("protonation", `pH ${body.ph} · ${body.groups.length} groups`);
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
// Around a picked residue, show sidechains and waters this close (Å).
const NEAR = 5;
const WATER = ["HOH", "WAT", "DOD"];
const BACKBONE = ["N", "C", "O", "H", "OXT"];

let selected = null;
let hoverLabel = null;

function clearSelection() {
  selected = null;
  selectionStyles = [];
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

// Record a style the pick adds, so a hover can repaint without losing it.
function addSelectionStyle(selection, style) {
  const withoutH = noHydrogens(selection);
  selectionStyles.push({ selection: withoutH, style });
  viewer.addStyle(withoutH, style);
}

function focusResidue(chain, resi) {
  if (!model) return;
  viewer.removeAllShapes();
  viewer.removeAllLabels();
  hoverLabel = null;

  const selection = { chain, resi };
  // Redraw the base styles so the previous pick goes back to normal.
  selectionStyles = [];
  baseStyles();

  const atoms = viewer.selectedAtoms({});
  const picked = atoms.find((a) => a.resi === resi && (a.chain || "A") === chain);
  const bonds = hydrogenBonds(atoms, chain, resi);

  // Neighbourhood: residues with any atom within NEAR Å of the picked one.
  // Their sidechains show as thin grey sticks; crystallographic waters as
  // small red spheres, as on the RCSB page.
  const mine = atoms.filter((a) => a.resi === resi && (a.chain || "A") === chain);
  const near = new Map();
  for (const a of atoms) {
    const key = residueKey(a);
    if (near.has(key) || (a.resi === resi && (a.chain || "A") === chain)) continue;
    if (mine.some((m) => distance(a, m) <= NEAR)) near.set(key, a);
  }
  let waters = 0;
  for (const a of near.values()) {
    const sel = { chain: a.chain, resi: a.resi };
    if (WATER.includes(a.resn)) {
      addSelectionStyle(sel, { sphere: { color: "red", radius: 0.35 } });
      waters++;
    } else if (!a.hetflag) {
      // Sidechain plus CA, so the stick meets the cartoon.
      addSelectionStyle({ ...sel, not: { atom: BACKBONE } }, { stick: { radius: 0.12 } });
    }
  }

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
    // Waters are already drawn as spheres.
    if (!WATER.includes(bond.to.resn)) {
      addSelectionStyle({ chain: bond.to.chain, resi: bond.to.resi },
                        { stick: { colorscheme: "cyanCarbon", radius: 0.12 } });
    }
  }

  // The picked residue last, thicker and yellow, so it stands out.
  addSelectionStyle(selection, { stick: { colorscheme: "yellowCarbon", radius: 0.2 } });

  // Frame the whole neighbourhood, not just the picked residue.
  // zoomTo fits the atoms edge to edge, so back off a little for context.
  viewer.zoomTo({ byres: true, within: { distance: NEAR, sel: selection } });
  viewer.zoom(0.75);
  viewer.render();

  selected = { chain, resi };
  const name = picked ? picked.resn : "?";
  const partners = [...new Set(bonds.map((b) => `${b.to.resn} ${b.to.resi}`))];
  const waterNote = waters ? ` · ${waters} water${waters > 1 ? "s" : ""} within ${NEAR} Å` : "";
  selectionInfo.textContent = (partners.length
    ? `${name} ${resi} ${chain} — ${bonds.length} polar contacts: ${partners.slice(0, 6).join(", ")}`
    : `${name} ${resi} ${chain} — no polar contacts within ${HBOND_MAX} Å`) + waterNote;
}

// A translucent fat stick over the hovered residue reads as an outline around
// it, which is how the RCSB viewer marks what you're about to click.
const HOVER_STYLE = { stick: { radius: 0.35, color: "#58a6ff", opacity: 0.45 } };
// A click that moved this far (px) was a drag to rotate, not a pick.
const DRAG_SLOP = 5;

let hovered = null;

function makeClickable() {
  viewer.setClickable({}, true, (atom) => {
    pickedAt = Date.now();
    focusResidue(atom.chain || "A", atom.resi);
  });
  viewer.setHoverable({}, true,
    (atom) => {
      const key = `${atom.chain || "A"}:${atom.resi}`;
      if (hovered === key) return;
      hovered = key;
      if (hoverLabel) viewer.removeLabel(hoverLabel);
      hoverLabel = viewer.addLabel(`${atom.resn} ${atom.resi}${atom.chain ? " " + atom.chain : ""}`, {
        position: atom, fontSize: 11, backgroundOpacity: 0.7, inFront: true,
      });
      paint({ chain: atom.chain || "A", resi: atom.resi });
    },
    () => {
      hovered = null;
      if (hoverLabel) viewer.removeLabel(hoverLabel);
      hoverLabel = null;
      paint(null);
    });
}

// Clicking empty space zooms back out. 3Dmol only reports clicks on atoms, so
// watch the container too: a click there with no atom pick just before it hit
// the background.
let pickedAt = 0;
const viewerElement = document.getElementById("viewer");
let pressedAt = null;

viewerElement.addEventListener("mousedown", (event) => {
  pressedAt = { x: event.clientX, y: event.clientY };
});

viewerElement.addEventListener("mouseup", (event) => {
  const start = pressedAt;
  pressedAt = null;
  if (!start || !model) return;
  if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > DRAG_SLOP) return;
  // Let 3Dmol's own pick handler run first; if it did, it set pickedAt.
  setTimeout(() => {
    if (Date.now() - pickedAt > 200) resetView();
  }, 0);
});

resetViewButton.addEventListener("click", () => {
  if (!model) return;
  resetView();
});

document.getElementById("dl-pdb").addEventListener("click", () => {
  if (prepared.pdb) download(prepared.pdb, `${prepared.id}_pH${prepared.ph}.pdb`);
});
document.getElementById("dl-pqr").addEventListener("click", () => {
  if (prepared.pqr) download(prepared.pqr, `${prepared.id}_pH${prepared.ph}.pqr`);
});

// --- Stage cards -------------------------------------------------------------
// One card per preparation stage. A locked card can't be opened; finishing a
// stage unlocks and opens the next one.

const cards = [...document.querySelectorAll(".cards > .card")];

for (const card of cards) {
  card.querySelector("summary").addEventListener("click", (event) => {
    if (card.hasAttribute("data-locked")) event.preventDefault();
  });
}

function stageCard(id) {
  return document.getElementById(`card-${id}`);
}

function completeStage(id, statusText) {
  const index = cards.indexOf(stageCard(id));
  const card = cards[index];
  card.setAttribute("data-done", "");
  card.querySelector(".card-status").textContent = statusText;
  // Later stages worked on the old result: they need running again.
  for (const later of cards.slice(index + 1)) {
    later.removeAttribute("data-done");
    later.querySelector(".card-status").textContent = "";
  }
  const next = cards[index + 1];
  if (next && next.hasAttribute("data-locked")) {
    next.removeAttribute("data-locked");
    card.open = false;
    next.open = true;
    next.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  refreshStageButtons();
}

// Each stage's button depends on the ones before it, so refresh them together.
function refreshStageButtons() {
  if (typeof refreshScButton === "function") refreshScButton();
  if (typeof refreshRunButton === "function") refreshRunButton();
  if (typeof refreshCleanupButton === "function") refreshCleanupButton();
}

function resetStages() {
  cards.forEach((card, i) => {
    card.removeAttribute("data-done");
    card.querySelector(".card-status").textContent = "";
    card.toggleAttribute("data-locked", i > 0);
    card.open = i === 0;
  });
  document.getElementById("sc-results").hidden = true;
  document.getElementById("cleanup-results").hidden = true;
  document.getElementById("results").hidden = true;
  refreshStageButtons();
}

// --- Stage 2: sidechains & missing segments ----------------------------------

const scButton = document.getElementById("run-sidechains");
const scNote = document.getElementById("sc-note");
const scLoops = document.getElementById("sc-loops");
const licenseInput = document.getElementById("oe-license");
const licenseNote = document.getElementById("oe-license-note");
const loopDbInput = document.getElementById("oe-loopdb");
const scEngineRadios = document.querySelectorAll('input[name="sc-engine"]');
const ENGINE_NAMES = { spruce: "Spruce", promod3: "ProMod3", alphafold: "AlphaFold DB" };

let engineInfo = null; // from /api/engines: what's installed, where the license is
let rebuilt = null;    // last stage-2 result

function currentScEngine() {
  return document.querySelector('input[name="sc-engine"]:checked').value;
}

function refreshScButton() {
  const engine = currentScEngine();
  for (const box of document.querySelectorAll("[data-sc-engine]")) {
    box.hidden = box.dataset.scEngine !== engine;
  }
  const info = engineInfo && engineInfo[engine];
  let problem = null;
  if (!currentId || !stageCard("cleanup").hasAttribute("data-done")) problem = "Resolve conformers first.";
  else if (info && !info.installed) problem = `${ENGINE_NAMES[engine]} isn't installed on the server.`;
  else if (engine === "spruce" && !licenseInput.value.trim()) problem = "Locate your OpenEye license file first.";
  scButton.disabled = Boolean(problem);
  scNote.textContent = problem || `Runs ${ENGINE_NAMES[engine]} on the cleaned ${currentId}.`;
}

function describeLicense() {
  const auto = engineInfo && engineInfo.spruce.license;
  const typed = licenseInput.value.trim();
  if (!typed) {
    licenseNote.textContent = "Not found automatically. Find oe_license.txt on your computer and paste its full path.";
    licenseNote.className = "warn";
  } else if (typed === auto) {
    licenseNote.textContent = "Found automatically (OE_LICENSE or your home folder).";
    licenseNote.className = "hint";
  } else {
    licenseNote.textContent = "The server checks this path when you run Spruce.";
    licenseNote.className = "hint";
  }
}

async function loadEngines() {
  try {
    engineInfo = await (await fetch("/api/engines")).json();
  } catch {
    return; // server down: load() already says so
  }
  for (const radio of scEngineRadios) {
    const info = engineInfo[radio.value];
    if (info && !info.installed) {
      radio.disabled = true;
      radio.parentElement.append(" (not installed)");
    }
  }
  licenseInput.value = localStorage.getItem("oeLicense") || engineInfo.spruce.license || "";
  loopDbInput.value = localStorage.getItem("oeLoopDb") || "";
  describeLicense();
  refreshScButton();
}

licenseInput.addEventListener("input", () => {
  localStorage.setItem("oeLicense", licenseInput.value.trim());
  describeLicense();
  refreshScButton();
});
loopDbInput.addEventListener("input", () => localStorage.setItem("oeLoopDb", loopDbInput.value.trim()));

// A page can't read real paths from a file picker, so the (local) server
// opens the system's folder dialog and searches the chosen folder for us.
const pickButton = document.getElementById("pick-oe-folder");
const pickNote = document.getElementById("pick-oe-note");

pickButton.addEventListener("click", async () => {
  pickButton.disabled = true;
  pickNote.textContent = "Choose a folder in the dialog that just opened (it may be behind this window).";
  pickNote.className = "hint";
  try {
    const resp = await fetch("/api/pick-folder", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    const body = await resp.json();
    if (!resp.ok) throw new Error(body.error || `HTTP ${resp.status}`);
    if (body.cancelled) {
      pickNote.textContent = "No folder chosen.";
      return;
    }
    const found = [];
    if (body.license) {
      licenseInput.value = body.license;
      localStorage.setItem("oeLicense", body.license);
      found.push("license");
    }
    if (body.loopDb) {
      loopDbInput.value = body.loopDb;
      localStorage.setItem("oeLoopDb", body.loopDb);
      found.push("loop database");
    }
    pickNote.textContent = found.length
      ? `Found the ${found.join(" and ")} in ${body.folder}.`
      : `No license or loop database in ${body.folder}. Try another folder.`;
    pickNote.className = found.length ? "hint" : "warn";
    describeLicense();
    refreshScButton();
  } catch (err) {
    pickNote.textContent = err.message;
    pickNote.className = "warn";
  } finally {
    pickButton.disabled = false;
  }
});
for (const radio of scEngineRadios) radio.addEventListener("change", refreshScButton);

function showRebuilt(body) {
  rebuilt = body;
  const loops = body.built.loops;
  const residues = loops.reduce((n, l) => n + l.to - l.from + 1, 0);
  document.getElementById("sc-summary").textContent =
    `${body.missing.partial} incomplete sidechains, ${body.missing.gaps} internal gaps ` +
    `(${body.missing.gapResidues} residues) in the deposited file. ` +
    `${loops.length} of ${body.missing.gaps} gaps closed.`;

  // Same behaviour as the pKa table: click or Enter zooms to the residue.
  const rows = document.getElementById("sc-built");
  rows.replaceChildren();
  const add = (cells, chain, resi) => {
    const row = rows.insertRow();
    row.tabIndex = 0;
    row.addEventListener("click", () => focusResidue(chain, resi));
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        focusResidue(chain, resi);
      }
    });
    for (const text of cells) row.insertCell().textContent = text;
  };
  for (const l of loops) {
    const n = l.to - l.from + 1;
    add([`${l.chain} ${l.from}–${l.to}`, "Segment", `${n} residue${n > 1 ? "s" : ""}`], l.chain, l.from);
  }
  for (const s of body.built.sidechains) {
    const [resn, resi, chain] = s.split(" ");
    add([`${resn} ${resi} ${chain}`, "Sidechain", "1 residue"], chain, Number(resi));
  }
  document.getElementById("sc-notes").textContent = body.notes.join(" ");
  document.getElementById("sc-results").hidden = false;
  return { loops: loops.length, residues };
}

async function runSidechains() {
  const engine = currentScEngine();
  scButton.disabled = true;
  setStatus(`Rebuilding ${currentId} with ${ENGINE_NAMES[engine]}…`);
  try {
    const resp = await fetch("/api/sidechains", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: currentId,
        engine,
        loops: scLoops.checked,
        licensePath: licenseInput.value.trim(),
        loopDb: loopDbInput.value.trim(),
        pdb: working,
      }),
    });
    const body = await resp.json();
    showCommand("sc-command", body.command);
    if (!resp.ok) {
      showFailure("sc-error", body.detail);
      throw new Error(body.error || `HTTP ${resp.status}`);
    }
    // Spruce can finish and still have complained; show whatever it said.
    showFailure("sc-error", body.engineOutput, false);
    const counts = showRebuilt(body);
    working = body.structure;
    show({ data: body.structure, format: "pdb" });
    setStatus(`${body.id}: rebuilt with ${ENGINE_NAMES[engine]}` +
      (counts.loops ? `, ${counts.residues} residues added` : ""));
    completeStage("sidechains", `${ENGINE_NAMES[engine]} · ${counts.loops} segments`);
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    refreshScButton();
  }
}

scButton.addEventListener("click", runSidechains);
document.getElementById("dl-sc-pdb").addEventListener("click", () => {
  if (!rebuilt) return;
  const text = rebuilt.structure;
  download(text, `${rebuilt.id}_rebuilt.pdb`);
});

loadEngines();

// Hydrogens clutter a crowded site, so they can be turned off again.
document.getElementById("show-hydrogens").addEventListener("change", (event) => {
  showHydrogens = event.target.checked;
  if (selected) focusResidue(selected.chain, selected.resi);
  else paint(null);
});

// --- First-run tool setup ----------------------------------------------------
// On its first start the server installs its own tools (app/runtime.py). Say
// so under the status line until they're ready, instead of failing silently.

(function watchTools() {
  const note = document.createElement("p");
  note.id = "tools-note";
  note.className = "warn";
  note.hidden = true;
  statusLine.after(note);

  async function check() {
    let tools;
    try {
      tools = await (await fetch("/api/runtime")).json();
    } catch {
      return; // server down: load() already says so
    }
    if (tools.ready) {
      note.hidden = true;
      return;
    }
    note.hidden = false;
    note.textContent = tools.error
      ? `Tool setup failed: ${tools.error}. Restart the server to retry.`
      : `Installing the app's tools (first run only, ${Math.floor(tools.elapsed / 60)} min so far). ` +
        "Loading and viewing work now; the prep stages will once this finishes.";
    if (!tools.error) setTimeout(check, 10000);
  }
  check();
})();

// --- Showing what an engine ran, and what it said when it failed ----------

function showCommand(id, command) {
  const box = document.getElementById(id);
  box.querySelector("pre").textContent = command || "";
  box.hidden = !command;
}

function showFailure(id, detail, failed = true) {
  const box = document.getElementById(id);
  // Engines explain themselves over many lines; keep all of it, open by
  // default when the run failed, since that's when you want to read it.
  box.querySelector("pre").textContent = detail || "";
  box.hidden = !detail;
  box.open = Boolean(detail) && failed;
  box.classList.toggle("failure", failed);
  box.querySelector("summary").textContent = failed ? "Engine output (failed)" : "Engine output";
}

// --- Stage 1: ALTLOCs & cleanup ---------------------------------------------
// One conformer per residue, before anything is built or protonated.

const cleanupButton = document.getElementById("run-cleanup");
const cleanupNote = document.getElementById("cleanup-note");
const cleanupResults = document.getElementById("cleanup-results");
const altlocBody = document.querySelector("#altloc-table tbody");

function refreshCleanupButton() {
  cleanupButton.disabled = !currentId;
  cleanupNote.textContent = currentId
    ? `Picks one conformer per residue in ${currentId}.`
    : "Load a structure first.";
}

function showCleanup(body) {
  const report = body.report;
  const parts = [];
  parts.push(report.residues
    ? `${report.residues} residues had alternate conformers`
    : "No alternate conformers in this entry");
  if (report.droppedAltloc) parts.push(`${report.droppedAltloc} atoms dropped`);
  if (report.droppedZeroOccupancy) parts.push(`${report.droppedZeroOccupancy} zero-occupancy atoms removed`);
  if (report.close.length) parts.push(`${report.close.length} near ties worth checking`);
  document.getElementById("cleanup-summary").textContent = parts.join(" · ") + ".";

  altlocBody.replaceChildren();
  for (const decision of report.decisions) {
    const row = altlocBody.insertRow();
    row.className = decision.close ? "borderline" : "";
    row.tabIndex = 0;
    row.addEventListener("click", () => focusResidue(decision.chain, decision.resi));
    row.insertCell().textContent = `${decision.resi} ${decision.chain}`;
    row.insertCell().textContent = decision.chose;
    row.insertCell().textContent = decision.over.join(", ");
    row.insertCell().textContent = decision.occupancy.toFixed(2);
  }
  cleanupResults.hidden = false;
}

async function runCleanup() {
  cleanupButton.disabled = true;
  setStatus(`Resolving conformers in ${currentId}…`);
  try {
    const resp = await fetch("/api/cleanup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: currentId,
        altloc: document.querySelector('input[name="altloc"]:checked').value,
        dropZeroOccupancy: document.getElementById("drop-zero-occ").checked,
      }),
    });
    const body = await resp.json();
    showCommand("cleanup-command", body.command);
    if (!resp.ok) {
      showFailure("cleanup-error", body.detail);
      throw new Error(body.error || `HTTP ${resp.status}`);
    }
    showFailure("cleanup-error", "");
    showCleanup(body);
    working = body.structure;
    show({ data: body.structure, format: "pdb" });
    const kept = body.report.residues;
    setStatus(`${body.id}: ${kept ? `${kept} conformers resolved` : "no alternate conformers"}`);
    completeStage("cleanup", kept ? `${kept} residues` : "nothing to do");
  } catch (err) {
    setStatus(err.message, true);
  } finally {
    refreshCleanupButton();
  }
}

cleanupButton.addEventListener("click", runCleanup);
refreshCleanupButton();

// --- Stage 3: clashes (not built yet) ------------------------------------------
// Until clash fixing exists, let the user skip it and go on to protonation.
document.getElementById("skip-clashes").addEventListener("click", () => {
  completeStage("clashes", "skipped");
});
