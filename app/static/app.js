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

function show(structure) {
  viewer.clear();
  viewer.addModel(structure.data, structure.format);
  // Protein as a rainbow cartoon, ligands as sticks, waters hidden.
  viewer.setStyle({}, { cartoon: { color: "spectrum" } });
  viewer.setStyle({ hetflag: true, not: { resn: ["HOH", "WAT"] } }, { stick: { colorscheme: "greenCarbon" } });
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
