"use strict";
const $ = id => document.getElementById(id);
const limit = 16 * 1024 * 1024;
const labels = {
  input: "Read audit file", format: "Audit format and configuration", commitments: "Independent dice commitments",
  observation: "Saved commitment snapshot", beacons: "drand beacon signatures",
  rolls: "Cryptographic rolls and sequence", game: "Game rules and final state"
};
let latestReport = null;
let busy = false;
function clearReport() {
  latestReport = null; $("empty").hidden = false; $("report").hidden = true; $("format").hidden = true;
  $("message").textContent = "";
  $("statistics-section").hidden = true; $("statistics-grid").replaceChildren();
  renderEvidence(null);
}
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
function selected() {
  clearReport();
  const file = $("audit").files[0];
  $("file-hint").textContent = file ? file.name : "Choose or drop your audit file here";
}
$("audit").addEventListener("change", selected);
$("observed").addEventListener("change", clearReport);
const drop = $("drop");
drop.addEventListener("dragover", event => {event.preventDefault();drop.classList.add("dragging");});
drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
drop.addEventListener("drop", event => {
  event.preventDefault();drop.classList.remove("dragging");
  if (!busy && event.dataTransfer.files.length === 1) {
    $("audit").files = event.dataTransfer.files;selected();
  }
});
const decimal = new Intl.NumberFormat(undefined, {minimumFractionDigits:2, maximumFractionDigits:2});
const integer = new Intl.NumberFormat(undefined, {maximumFractionDigits:0});
const number = value => value === null ? "—" : decimal.format(value);
function faceLabel(value) {
  // JSON notation keeps e.g. the number 1, the string "1", and true distinct.
  return JSON.stringify(value);
}
function statisticCard(die, title, color, overall = false) {
  const card = make("article", undefined, "dice-card");
  if (["yellow","red","blue","green"].includes(color)) card.classList.add(color);
  if (overall) card.classList.add("overall");
  const heading = make("div", undefined, "dice-heading");
  const name = make("h3", title);
  const dot = make("span", undefined, "player-dot");
  dot.setAttribute("aria-hidden", "true");
  if (["yellow","red","blue","green"].includes(color)) dot.classList.add(color);
  name.prepend(dot);
  heading.append(name, make("strong", integer.format(die.total) + (die.total === 1 ? " roll" : " rolls"), "dice-total"));
  card.append(heading);
  const meta = make("div", undefined, "dice-meta");
  if (!overall) meta.append(make("span", integer.format(die.sides) + (die.sides === 1 ? " face position" : " face positions")));
  if (die.expected_mean !== null) {
    meta.append(make("span", "Mean: " + number(die.mean)), make("span", "Expected mean: " + number(die.expected_mean)));
  }
  card.append(meta);
  const table = make("table", undefined, "dice-table");
  const thead = make("thead"), hr = make("tr");
  for (const label of ["Value", "Count", "Frequency", "Expected"]) {
    const th = make("th", label); th.scope = "col"; hr.append(th);
  }
  thead.append(hr); table.append(thead);
  const tbody = make("tbody");
  for (const face of die.faces) {
    const row = make("tr");
    const label = faceLabel(face.face);
    const th = make("th", label); th.scope = "row";
    if (face.slots > 1 && !overall) th.append(make("small", face.slots + " positions", "face-slots"));
    row.append(th, make("td", integer.format(face.count)));
    const share = make("td", undefined, "share-cell");
    const frequency = make("div", undefined, "frequency");
    const track = make("div", undefined, "frequency-track");
    const bar = make("progress");
    bar.max = 100; bar.value = face.percent ?? 0;
    bar.setAttribute("aria-label", "Value " + label + " observed frequency");
    const marker = make("span", undefined, "expected-marker");
    marker.style.left = Math.min(99.5, face.expected_percent) + "%";
    marker.setAttribute("aria-hidden", "true");
    track.append(bar, marker);
    frequency.append(track, make("span", face.percent === null ? "—" : number(face.percent) + "%", "percentage"));
    share.append(frequency); row.append(share);
    const expected = make("td", undefined, "expected-cell");
    expected.append(make("span", number(face.expected_percent) + "%"), make("small", number(face.expected_count) + " rolls"));
    row.append(expected); tbody.append(row);
  }
  table.append(tbody); card.append(table);
  return card;
}
function renderStatistics(stats, players, complete, scope, rollCount) {
  const section = $("statistics-section"), grid = $("statistics-grid");
  grid.replaceChildren();
  section.hidden = !stats;
  if (!stats) return;
  $("expected-percent-block").hidden = stats.expected_percent === null;
  $("expected-mean-block").hidden = stats.expected_mean === null;
  $("expected-percent").textContent = number(stats.expected_percent) + "%";
  $("expected-mean").textContent = number(stats.expected_mean);
  $("statistics-scope").textContent = scope === "dice"
    ? integer.format(stats.total) + " verified outcomes across " + integer.format(rollCount) + " completed roll requests."
    : (complete ? "Complete game" : "Verified history so far") +
      " · " + integer.format(stats.total) + " verified rolls, including opening rolls and tie-breaks.";
  if (!stats.overall && stats.dice.length > 1) $("statistics-scope").textContent += " Combined statistics omitted: the dice have different theoretical distributions.";
  for (const die of stats.dice) {
    const player = players.find(p => p.color === die.color);
    grid.append(statisticCard(die, player ? player.name : die.label || die.id, die.color));
  }
  if (stats.overall) grid.append(statisticCard(stats.overall, "All dice combined", null, true));
}
function display(report) {
  latestReport = report;
  $("empty").hidden = true; $("report").hidden = false;
  $("format").hidden = typeof report.format !== "string";
  $("format").textContent = report.format || "";
  const valid = report.verified === true, complete = valid && report.complete === true;
  const domino = report.format === "domino-audit-v1";
  const names = domino ? {...labels, commitments:"VerifCards deck commitment", deal:"Shuffle and four hands of seven tiles", game:"Turns, passes, scores and winners"} : labels;
  const diceOnly = report.scope === "dice";
  $("verdict").className = "verdict" + (valid ? complete || diceOnly ? "" : " partial" : " failed");
  $("result-title").textContent = complete ? "Verified complete game" : valid ? diceOnly ? "Verified dice history" : "Verified incomplete history" : "Verification failed";
  $("result-detail").textContent = complete ? "The provided game ended legally and its cryptographic proofs are valid." :
    valid ? diceOnly ? "The supplied dice history and individual proofs are valid. No application rules have been checked." : "The supplied history is consistent, but no completed game is proven." :
    "At least one check failed. This file must not be treated as a verified audit.";
  $("overview").hidden = !valid;
  $("checks").replaceChildren();
  for (const check of report.checks || []) {
    const row = make("li", undefined, check.status);
    const status = {passed:["✓","Passed"],failed:["×","Failed"],not_checked:["—","Not checked"]}[check.status] || ["—","Unknown"];
    row.append(make("span", status[0],"check-mark"),make("strong",names[check.id] || check.id),make("span",status[1],"state"));
    if (check.error) row.append(make("span", check.error,"error"));
    $("checks").append(row);
  }
  if (valid) {
    const players = report.players || [];
    const winner = players.find(p => p.color === report.winner);
    $("winner").textContent = winner ? winner.name : "Not decided";
    $("winner-block").hidden = diceOnly;
    $("rolls-label").textContent = diceOnly ? "Completed roll requests" : "Verified rolls";
    $("rolls").textContent = integer.format(report.roll_count);
    if (report.pending) $("result-detail").textContent += " A draw was pending.";
    if (report.observation_matched) $("result-detail").textContent += " The supplied commitment snapshot matches.";
  }
  if (valid && domino) {
    const d = report.domino;
    $("winner").textContent = d.winners.map(i => "Seat " + (i+1)).join(" / ");
    $("rolls-label").textContent = "Moves including passes";
    $("rolls").textContent = d.moves + " (" + d.passes + " passes)";
    $("result-title").textContent = "Verified Dominó hand";
    $("result-detail").textContent = "Quicknet #" + d.round + " · " + (d.blocked ? "Blocked" : "Domino") +
      " · Remaining points by seat (1–4): " + d.scores.join(", ") + ". " +
      (report.observation_matched ? "Saved commitment matches." : "No separate commitment supplied.") +
      " The replay checks legality, not player identity or when the commitment was saved.";
  }
  renderEvidence(report);
  renderStatistics(valid ? report.statistics : null, report.players || [], complete, report.scope, report.roll_count);
  $("download").hidden = false;
}
$("verify-form").addEventListener("submit", async event => {
  event.preventDefault();
  const audit = $("audit").files[0], observed = $("observed").files[0];
  if (!audit || busy) return;
  clearReport();
  if (audit.size > limit || (observed && observed.size > limit)) {
    $("message").textContent = "File exceeds the 16 MiB limit.";
    return;
  }
  busy = true; $("audit").disabled = true; $("observed").disabled = true;
  $("verify").disabled = true; $("verify").textContent = "Verifying…";
  $("message").textContent = "Checking cryptographic proofs. Large histories may take a moment.";
  try {
    const response = await fetch("/api/v1/verify", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({audit:await audit.text(),observed:observed ? await observed.text():null})
    });
    const report = await response.json();
    if (!Array.isArray(report.checks)) throw new Error("Unexpected verifier response");
    display(report);
    $("message").textContent = "";
  } catch (error) {
    display({verified:false,complete:false,checks:[{id:"input",status:"failed",error:String(error)}]});
    $("message").textContent = "Could not complete verification.";
  } finally {
    busy = false; $("audit").disabled = false; $("observed").disabled = false;
    $("verify").disabled = false; $("verify").textContent = "Verify audit";
  }
});
$("download").addEventListener("click", () => {
  if (!latestReport) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(latestReport,null,2)],{type:"application/json"}));
  const link = document.createElement("a");
  link.href = url;link.download = "verifaudit-report.json";
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});

// The public evidence is supplied by the verifier, never extracted from an
// unchecked upload. External links are optional; verification works offline.
const evidenceCopy = {
  en: {
    title: "Where did my dice rolls come from?",
    intro: "The dice were derived from public randomness signed by drand, an external network run by the League of Entropy, a group of independent organizations. VerifAudit checked that source and recalculated every completed outcome in your file.",
    flowLabel: "Randomness flow from drand to the application",
    requestFlow: "Request chain",
    returnFlow: "Results return: drand → VerifRand → VerifDices → Parchis. VerifRand derives a verifiable index from the signed public value, VerifDices maps it to a die face, and Parchis uses it in the game.",
    drand: "External network publishes signed random values at scheduled intervals, independently of game requests.",
    rand: "A separate committed key for each die derives a provable sequence from that value.",
    dices: "Maps each verified index to a configured face.",
    game: "Uses those faces in the game and records the moves.",
    round: "Round", rounds: "public rounds", oneRound: "public round", keys: "independent dice keys", oneKey: "independent die key", results: "verified outcomes", oneResult: "verified outcome", recorded: "Recorded game rules replayed",
    independentTitle: "Check it yourself — no need to trust the game’s website",
    independent: "Open the public record for a round below. Compare round, randomness and signature with the values shown here. They should match exactly. VerifAudit also checked the signature mathematically, using drand’s fixed public key, not a key supplied by the game. A link alone is not the cryptographic check.",
    beaconsTitle: "Public records used by your dice",
    beaconsIntro: "The game does not wait for drand on every roll. Each die uses its committed round as a starting point for the whole sequence; several dice may share a round but have different keys.",
    signatureValid: "✓ Signature and random value verified", scheduled: "Scheduled publication (UTC)",
    usedBy: "Used by", randomness: "randomness — public random value", signature: "signature — proof from drand",
    publicRecord: "Open public drand record ↗", mirror: "Check another public endpoint ↗",
    chain: "Network identity and public key", chainHash: "Chain hash", publicKey: "Public key", scheme: "Signature scheme",
    networkInfo: "Public network parameters ↗", documentation: "drand documentation ↗", website: "About drand ↗",
    drawsTitle: "Follow a real roll from your file",
    drawsIntro: "Every completed roll was checked individually, in order, against its die’s fixed key, public round and configured faces. Expand a die to see a real example and its proof. The original JSON contains all the proofs.",
    die: "Die", faces: "face positions", example: "Example: roll", shown: "recorded face", mapped: "Verified index", index: "Verified face index (starts at 0)",
    details: "View cryptographic details", session: "VerifDices session ID", receipt: "VerifRand commitment ID",
    dieKey: "Die’s committed public key", algorithm: "Derivation algorithm", range: "Allowed index range",
    output: "Verified VRF output", proof: "VRF proof", path: "Proof location in original JSON (JSON Pointer)",
    noRolls: "This die has no completed rolls yet; its public anchor was verified.",
    proven: "What this proves", limits: "What it cannot prove alone",
    provenItems: ["The public random value and signature are genuine for the specified drand round.", "With the same committed key, round and roll index, there is only one valid result. If the game changes a 4 to a 6, for example, verification fails."],
    gameProven: "The moves and final board match the Parchis rules, including the bot strategy for timeout and Away moves.",
    automationLimit: "The audit checks the claimed movement deadlines and automatic choices, not whether a player actually disconnected or the timeout elapsed in real time.",
    limitItems: ["The administrator holding a die’s secret key can predict future rolls after the public value is known.", "A final file cannot establish that the commitments really existed before drand published the value, or that the operator did not discard other sessions or hide the end of a history."],
    matched: "Your separately supplied commitment snapshot matches. It matters if you actually saved it before the public round; this check cannot establish when it was saved.",
    unmatched: "No separately saved commitment snapshot was supplied. To establish the timing yourself, save one before the round is published and compare it with the final export.",
    confirmed: "Asks VerifDices to prepare the next two players’ personal dice and reveals each result on its legal turn.",
    freshDraw: "Manages independent dice sessions and asks VerifRand for verifiable randomness.",
    binding: "Hash of the preceding board and history",
    claimedObserved: "Receipt seen by game (claimed UTC time)",
    separateMatch: "Matches the separately supplied commitment",
    separateMissing: "No separately supplied observation for this roll",
    freshRand: "Commits independent keys, selects an eligible future round and retrieves its public value from drand.",
    freshBeacons: "Opening and tie-break dice share a future beacon but have independent keys. During play the next two players’ personal dice are prepared independently before movement. A six reserves a new result for the repeating player without replacing the other player’s commitment. VerifRand selects each group’s first eligible future beacon across Quicknet and Evmnet. The verifier reconstructs the exact reservations and legal turns; players see only their own result when it is revealed.",
    freshDraws: "Every completed roll has its own verified session and key. Here is the first example for each player. Select any public round above to inspect its signed value; the original JSON contains every proof.",
    chooseRound: "Choose a public round",
    freshProven: "Every roll uses a new key bound to its player, personal index and confirmed history at reservation. Independent dice can select the same public round; they never share a secret key.",
    freshLimit: "The operator can know the two prepared future personal results after their beacons appear, before the players make their moves. The audit checks that reservations are not substituted or reassigned, but cannot prove the operator ignored this knowledge.",
    freshObservation: "Matching independent observations",
    freshUnmatched: "No separately captured commitments supplied. Download the browser's observed commitments file (Compromisos) from Parchis and provide it here. It can corroborate the commitments you saw before publication.",
    freshTime: "A matching file does not establish when you actually saved it; a final export alone cannot prove independent timing or detect hidden discarded sessions.",
    exampleRound: "Public round of this example",
    jump: "See public randomness and how it was verified ↓"
  },
  es: {
    title: "¿De dónde han salido mis tiradas?",
    intro: "Los dados se derivaron de un valor aleatorio público firmado por drand, una red externa gestionada por la League of Entropy, un grupo de organizaciones independientes. VerifAudit comprobó ese origen y recalculó cada resultado completado de tu archivo.",
    flowLabel: "Recorrido de la aleatoriedad desde drand hasta la aplicación",
    requestFlow: "Cadena de peticiones",
    returnFlow: "El resultado vuelve: drand → VerifRand → VerifDices → Parchis. VerifRand deriva un índice verificable del valor público firmado, VerifDices lo convierte en una cara y Parchis la utiliza en la partida.",
    drand: "Una red externa publica valores aleatorios firmados a intervalos fijos, independientemente de las peticiones del juego.",
    rand: "Cada dado tiene su propia clave fija. Con ella y ese valor obtiene una secuencia demostrable.",
    dices: "Convierte cada índice verificado en una cara del dado.",
    game: "Utiliza las caras obtenidas y registra los movimientos.",
    round: "Ronda", rounds: "rondas públicas", oneRound: "ronda pública", keys: "claves independientes de dados", oneKey: "clave independiente de dado", results: "resultados verificados", oneResult: "resultado verificado", recorded: "Reglas y jugadas reconstruidas",
    independentTitle: "Compruébalo tú mismo, sin fiarte de la web del juego",
    independent: "Abre el registro público de una ronda de abajo. Compara los campos round, randomness y signature con los que ves aquí. Deben coincidir exactamente. Además, VerifAudit comprobó matemáticamente la firma con la clave pública fija de drand, no una clave proporcionada por el juego. El enlace por sí solo no es la comprobación criptográfica.",
    beaconsTitle: "Registros públicos utilizados por tus dados",
    beaconsIntro: "No se espera a drand en cada tirada. Cada dado utiliza su ronda comprometida como punto de partida para toda la secuencia; varios dados pueden compartir ronda, pero tienen claves distintas.",
    signatureValid: "✓ Firma y valor aleatorio verificados", scheduled: "Publicación programada (UTC)",
    usedBy: "Utilizada por", randomness: "randomness — valor aleatorio público", signature: "signature — firma de drand",
    publicRecord: "Abrir registro público de drand ↗", mirror: "Consultar otro servidor público ↗",
    chain: "Identidad de la red y clave pública", chainHash: "Identificador de la red", publicKey: "Clave pública", scheme: "Esquema de firma",
    networkInfo: "Parámetros públicos de la red ↗", documentation: "Documentación de drand ↗", website: "Qué es drand ↗",
    drawsTitle: "Sigue una tirada real de tu archivo",
    drawsIntro: "Cada tirada completada se comprobó individualmente, en orden, utilizando la clave fija de su dado, la ronda pública y las caras configuradas. Despliega un dado para ver un ejemplo real y su prueba. El JSON original contiene todas las pruebas.",
    die: "Dado", faces: "posiciones de cara", example: "Ejemplo: tirada", shown: "cara registrada", mapped: "Índice verificado", index: "Índice de cara verificado (empieza en 0)",
    details: "Ver datos de la prueba criptográfica", session: "ID de sesión de VerifDices", receipt: "ID del compromiso de VerifRand",
    dieKey: "Clave pública comprometida del dado", algorithm: "Algoritmo de derivación", range: "Intervalo permitido de índices",
    output: "Resultado VRF verificado", proof: "Prueba VRF", path: "Ubicación de la prueba en el JSON original (JSON Pointer)",
    noRolls: "Este dado aún no tiene tiradas completas; se verificó su anclaje público.",
    proven: "Qué demuestra", limits: "Qué no puede demostrar por sí solo",
    provenItems: ["El valor aleatorio público y su firma son auténticos para la ronda indicada de drand.", "Con la misma clave comprometida, ronda e índice de tirada solo hay un resultado válido. Si el juego cambia un 4 por un 6, por ejemplo, la verificación falla."],
    gameProven: "Las jugadas y el tablero final coinciden con las reglas de parchís, incluida la estrategia de los bots aplicada por tiempo agotado o en modo Away.",
    automationLimit: "La auditoría comprueba los plazos declarados y las decisiones automáticas, no si un jugador se desconectó realmente ni si transcurrió ese tiempo real.",
    limitItems: ["El administrador que tiene la clave secreta de un dado puede anticipar las tiradas futuras cuando ya se conoce el valor público.", "Un archivo final no permite demostrar que los compromisos existieran realmente antes de la publicación de drand, ni que el operador no haya descartado otras sesiones u ocultado el final de un historial."],
    matched: "El compromiso inicial que has aportado por separado coincide. Es relevante si lo guardaste antes de la ronda pública; la comprobación no demuestra cuándo lo guardaste.",
    unmatched: "No has aportado un compromiso inicial guardado por separado. Para comprobar tú mismo el momento del compromiso, guárdalo antes de que se publique la ronda y compáralo con el archivo final.",
    confirmed: "Pide a VerifDices preparar los dados personales de los dos próximos jugadores y revela cada resultado cuando corresponde.",
    freshDraw: "Gestiona sesiones de dados independientes y solicita aleatoriedad verificable a VerifRand.",
    binding: "Huella del tablero e historial anteriores",
    claimedObserved: "Recepción del compromiso por el juego (hora UTC declarada)",
    separateMatch: "Coincide con el compromiso aportado por separado",
    separateMissing: "Sin observación aportada por separado para esta tirada",
    freshRand: "Compromete claves independientes, selecciona una ronda futura elegible y consulta su valor público a drand.",
    freshBeacons: "Los dados iniciales y de desempate comparten una ronda futura, con claves independientes. Durante la partida se preparan en paralelo los dados personales de los dos próximos jugadores, antes de mover. Si sale un seis, se reserva otro resultado para quien repite sin sustituir el compromiso del otro jugador. VerifRand elige la primera ronda elegible entre Quicknet y Evmnet para cada grupo. El verificador reconstruye las reservas y los turnos legales; cada jugador solo recibe su resultado cuando le toca.",
    freshDraws: "Cada tirada completada tiene su propia sesión y clave verificadas. Aquí tienes el primer ejemplo de cada jugador. Selecciona cualquier ronda pública arriba para ver su valor firmado; el JSON original contiene todas las pruebas.",
    chooseRound: "Selecciona una ronda pública",
    freshProven: "Cada tirada usa una clave nueva vinculada a su jugador, índice personal e historial confirmado al reservarla. Dados independientes pueden elegir la misma ronda pública, pero nunca comparten la clave secreta.",
    freshLimit: "El operador puede conocer los dos resultados personales preparados cuando se publican sus rondas, antes de que los jugadores muevan. La auditoría comprueba que las reservas no se sustituyen ni reasignan, pero no puede demostrar que el operador ignoró esa información.",
    freshObservation: "Compromisos observados independientemente que coinciden",
    freshUnmatched: "No has aportado compromisos capturados por separado. Descarga el archivo de compromisos observados (Compromisos) desde Parchis y súbelo aquí. Permite contrastar lo que tu navegador recibió antes de la publicación.",
    freshTime: "La coincidencia del archivo no demuestra cuándo lo guardaste. Un archivo final por sí solo no prueba el momento de observación ni detecta sesiones descartadas y ocultas.",
    exampleRound: "Ronda pública de este ejemplo",
    jump: "Ver la aleatoriedad pública y cómo se ha verificado ↓"
  }
};
let evidenceLanguage = navigator.language.toLowerCase().startsWith("es") ? "es" : "en";
function evidenceLink(text, url) {
  const link = make("a", text);
  link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer";
  return link;
}
function proofValues(entries) {
  const dl = make("dl", undefined, "proof-values");
  for (const [label, value] of entries) {
    const field = make("div");
    field.append(make("dt", label), make("dd", String(value)));
    dl.append(field);
  }
  return dl;
}
function renderEvidenceFlow(evidence, game, perRoll, t, total, count) {
  const flow = $("evidence-flow");
  flow.replaceChildren();
  flow.classList.toggle("dice-only", !game);
  const label = perRoll ? t.requestFlow : t.flowLabel;
  $("evidence-flow-direction").textContent = label;
  $("evidence-flow-return").hidden = !perRoll;
  $("evidence-flow-return").textContent = perRoll ? t.returnFlow : "";
  flow.setAttribute("aria-label", label);
  const nodes = perRoll ? [
    ["Parchis", t.confirmed, "✓ " + t.recorded],
    ["VerifDices", t.freshDraw, count(total, t.oneResult, t.results)],
    ["VerifRand", t.freshRand, count(total, t.oneKey, t.keys)],
    ["drand · Quicknet / Evmnet", t.drand, count(evidence.beacons.length, t.oneRound, t.rounds)]
  ] : [
    ["drand · Quicknet / Evmnet", t.drand, count(evidence.beacons.length, t.oneRound, t.rounds)],
    ["VerifRand", t.rand, count(evidence.dice.length, t.oneKey, t.keys)],
    ["VerifDices", t.dices, count(total, t.oneResult, t.results)]
  ];
  if (game && !perRoll) nodes.push(["Parchis", t.game, "✓ " + t.recorded]);
  for (const [title, body, value] of nodes) {
    const node = make("li");
    node.append(make("strong", title), make("p", body), make("p", value, "flow-value"));
    flow.append(node);
  }
}
function renderEvidence(report) {
  const section = $("evidence-section");
  const evidence = report?.verified === true && report.evidence;
  section.hidden = !evidence;
  $("evidence-jump").hidden = !evidence;
  for (const id of ["evidence-flow", "evidence-independent", "beacons-grid", "chain-evidence", "draws-grid", "evidence-trust"]) $(id).replaceChildren();
  if (!evidence) return;
  const t = evidenceCopy[evidenceLanguage], chain = evidence.chain;
  section.lang = evidenceLanguage;
  $("evidence-jump").lang = evidenceLanguage;
  $("evidence-jump").querySelector("a").textContent = t.jump;
  $("evidence-en").setAttribute("aria-pressed", String(evidenceLanguage === "en"));
  $("evidence-es").setAttribute("aria-pressed", String(evidenceLanguage === "es"));
  for (const [id, value] of [["evidence-title", t.title], ["evidence-intro", t.intro], ["beacons-title", t.beaconsTitle], ["beacons-intro", t.beaconsIntro], ["chain-title", t.chain], ["draws-title", t.drawsTitle], ["draws-intro", t.drawsIntro]]) $(id).textContent = value;
  const game = report.scope === "game";
  const perRoll = evidence.mode === "per-roll";
  if(perRoll) {
    $("beacons-intro").textContent=t.freshBeacons;
    $("draws-intro").textContent=t.freshDraws;
  }
  const count = (n, singular, plural) => integer.format(n) + " " + (n === 1 ? singular : plural);
  const domino = evidence.mode === "domino";
  const names = new Map();
  if (!domino) {
    const total = evidence.dice.reduce((sum, die) => sum + die.verified_outcomes, 0);

    const colorNames = evidenceLanguage === "es" ? {yellow:"amarillo", blue:"azul", red:"rojo", green:"verde"} : {};
    evidence.dice.forEach((die, i) => {
      const player = (report.players || []).find(p => p.color === die.id);
      names.set(die.id, player ? player.name + " (" + (colorNames[die.id] || die.id) + ")" : t.die + " " + (i + 1));
    });
    renderEvidenceFlow(evidence, game, perRoll, t, total, count);
  }
  $("evidence-independent").append(make("strong", t.independentTitle), make("p", t.independent), evidenceLink(t.website, chain.website_url));
  function beaconCard(record) {
    const card = make("article", undefined, "evidence-card");
    card.append(make("h4", (record.network || chain.name)+" · "+t.round + " " + record.round),
      make("span", t.signatureValid, "evidence-passed"));
    const date = new Date(record.scheduled_at_ms);
    card.append(make("p", t.scheduled + ": " + (Number.isFinite(date.getTime()) ? date.toISOString() : record.scheduled_at_ms)));
    if (!domino) card.append(make("p", t.usedBy + ": " + record.dice.map(id => names.get(id)).join(", ") + " · " + count(record.verified_outcomes, t.oneResult, t.results)));
    for(const r of record.rolls || (record.roll ? [record.roll] : [])) {
      card.append(make("p", (names.get(r.color)||"")+" · "+t.example+" #"+r.index+" → "+t.shown+": "+faceLabel(r.value),"example-face"));
      card.append(make("p", t.claimedObserved+": "+(Number.isFinite(new Date(r.observed_at_ms).getTime())?new Date(r.observed_at_ms).toISOString():r.observed_at_ms)));
      card.append(make("p",r.independently_matched?t.separateMatch:t.separateMissing));
    }
    card.append(proofValues([[t.randomness, record.randomness], [t.signature, record.signature]]));
    for(const r of record.rolls || (record.roll ? [record.roll] : [])) {
      const details=make("details",undefined,"evidence-details");
      details.append(make("summary",t.details),proofValues([[t.binding,r.binding],[t.session,r.session_id],[t.receipt,r.receipt_id],[t.dieKey,r.public_key],[t.path,r.proof_path]]));
      if(r.allocation) details.append(proofValues([["VerifRand allocation",r.allocation.id],["Group",r.allocation.group],["Beacon selection (UTC)",new Date(r.allocation.selection.selected_at_ms).toISOString()],["Margin (ms)",r.allocation.selection.margin_ms]]));
      card.append(details);
    }
    const links = make("div", undefined, "evidence-actions");
    links.append(evidenceLink(t.publicRecord, record.url), evidenceLink(t.mirror, record.mirror_url));
    card.append(links); return card;
  }
  let roundSelect=null;
  if(perRoll && evidence.beacons.length>1) {
    const wrap=make("div",undefined,"round-picker");
    const label=make("label",t.chooseRound);label.htmlFor="round-select";
    roundSelect=make("select");roundSelect.id="round-select";
    for(const [i, record] of evidence.beacons.entries()) {
      const option=make("option", "#"+(i+1)+" · "+(record.network||chain.name)+" · "+t.round+" "+record.round+" · "+record.dice.map(id=>names.get(id)).join(", "));
      option.value=String(i);roundSelect.append(option);
    }
    const result=make("div");
    const show=()=>result.replaceChildren(beaconCard(evidence.beacons[roundSelect.selectedIndex]));
    roundSelect.addEventListener("change",show);
    wrap.append(label,roundSelect,result);$("beacons-grid").append(wrap);show();
  } else {
    for(const record of evidence.beacons) $("beacons-grid").append(beaconCard(record));
  }
  for(const network of evidence.chains?.length ? evidence.chains : [chain]) {
    $("chain-evidence").append(make("h4", network.name),proofValues([[t.chainHash, network.hash], [t.publicKey, network.public_key], [t.scheme, network.scheme]]));
    const links = make("div", undefined, "evidence-actions");
    links.append(evidenceLink(t.networkInfo, network.info_url), evidenceLink(t.documentation, network.documentation_url), evidenceLink(t.website, network.website_url));
    $("chain-evidence").append(links);
  }
  if (domino) return renderDomino(report, t, evidenceLanguage);
  for (const die of evidence.dice) {
    const card = make("article", undefined, "evidence-card");
    card.append(make("h4", names.get(die.id)), make("p", count(die.verified_outcomes, t.oneResult, t.results) + " · " + die.face_positions + " " + t.faces + " · " + (perRoll?t.exampleRound:t.round) + " " + (die.network||chain.name)+" "+die.round));
    const example = die.example;
    if (example) {
      if(perRoll && roundSelect) {
        const jump=make("button", t.exampleRound+": "+die.network+" "+die.round,"round-jump");
        jump.type="button";jump.addEventListener("click",()=>{roundSelect.value=String(evidence.beacons.findIndex(record=>record.chain_hash===die.chain_hash && record.round===die.round));roundSelect.dispatchEvent(new Event("change"));roundSelect.scrollIntoView({block:"center"});roundSelect.focus();});
        card.append(jump);
      }
      card.append(make("p", t.example + " #" + example.index + " → " + t.mapped + " " + example.face_index + " → " + t.shown + ": " + faceLabel(example.face), "example-face"));
    } else card.append(make("p", t.noRolls));
    const details = make("details", undefined, "evidence-details");
    details.append(make("summary", t.details));
    const values = [[t.session, die.session_id], [t.receipt, die.receipt_id], [t.dieKey, die.public_key], [t.algorithm, die.algorithm]];
    if (example) values.push([t.range, example.min + "…"+ example.max], [t.index, example.face_index], [t.output, example.vrf_output], [t.proof, example.vrf_proof], [t.path, example.proof_path]);
    details.append(proofValues(values)); card.append(details); $("draws-grid").append(card);
  }
  const proven = [...t.provenItems], limited = [...t.limitItems];
  if (game) {proven.push(t.gameProven);limited.push(t.automationLimit);}
  if(perRoll) {
    proven.push(t.freshProven);
    limited[0]=t.freshLimit;
    limited.push(report.observation_matched ?
      t.freshObservation+": "+evidence.observation_count+"/"+evidence.commitment_count+". "+t.freshTime :
      t.freshUnmatched+" "+t.freshTime);
  } else limited.push(report.observation_matched ? t.matched : t.unmatched);
  for (const [title, items] of [[t.proven, proven], [t.limits, limited]]) {
    const card = make("div"), list = make("ul");
    for (const item of items) list.append(make("li", item));
    card.append(make("h3", title), list); $("evidence-trust").append(card);
  }
}
for (const language of ["en", "es"]) {
  $("evidence-" + language).addEventListener("click", () => {
    evidenceLanguage = language;
    renderEvidence(latestReport);
  });
}

// Imported files use the exact same input and verification path as an upload.
// No JSON in a URL, no server-side fetching, and no executable embedded data.
const transferredAudit = $("imported-audit");
if (transferredAudit) {
  function loadTransferredFile(id, input, filename) {
    const source = $(id);
    if (!source) return false;
    const binary = atob(source.value);
    if (id === "imported-audit" && /"order"\s*:/.test(binary) && /"moves"\s*:/.test(binary)) filename = "mano.json";
    if (id === "imported-observed" && $("audit").files[0]?.name === "mano.json") filename = "compromiso.json";
    const bytes = new Uint8Array(binary.length);
    for (let i=0; i<binary.length; i++) bytes[i] = binary.charCodeAt(i);
    const transfer = new DataTransfer();
    transfer.items.add(new File([bytes], filename, {type:"application/json"}));
    $(input).files = transfer.files;
    source.remove();
    return true;
  }
  loadTransferredFile("imported-audit", "audit", "parchis-audit.json");
  if (loadTransferredFile("imported-observed", "observed", "parchis-observations.json")) {
    $("observed").closest("details").open = true;
  }
  selected();
  $("verify-form").requestSubmit();
}
