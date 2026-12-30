"use strict";
function renderDomino(report, t, lang) {
  const d = report.domino,
    e = report.evidence;
  const tr = (es, en) => (lang === "es" ? es : en);
  const seat = (i) => tr("Asiento ", "Seat ") + (i + 1);
  const tile = (c) => c.split("").join("–");
  const tiles = (cs) => cs.map(tile).join(" · ") || "—";
  $("evidence-title").textContent = tr(
    "¿Cómo se verificó esta mano?",
    "How was this hand verified?",
  );
  $("evidence-intro").textContent = tr(
    "VerifAudit reproduce el reparto a partir del secreto revelado y de la ronda firmada. Después juega cada turno con las fichas que recibió cada asiento.",
    "VerifAudit reconstructs the deal from the revealed secret and signed round, then replays each turn using the tiles held by each seat.",
  );
  $("evidence-flow-direction").textContent = tr(
    "Origen del reparto",
    "Origin of the deal",
  );
  $("evidence-flow-return").hidden = true;
  const flow = $("evidence-flow");
  flow.classList.remove("dice-only");
  for (const [name, desc] of [
    [
      "drand · Quicknet",
      tr(
        "Firma el valor público de la ronda.",
        "Signs the public round value.",
      ),
    ],
    [
      "VerifRand",
      tr(
        "Vincula la petición al compromiso y a esa ronda.",
        "Binds the request to the commitment and round.",
      ),
    ],
    [
      "VerifCards",
      tr(
        "Mezcla 28 fichas y reparte siete por asiento en orden circular.",
        "Shuffles 28 tiles and deals seven per seat in rotation.",
      ),
    ],
    [
      "Dominó",
      tr(
        "Comprueba salida, turnos, pases, cierre y puntuación.",
        "Checks the opening, turns, passes, ending and scores.",
      ),
    ],
  ]) {
    const node = make("li");
    node.append(make("strong", name), make("p", desc));
    flow.append(node);
  }
  $("beacons-intro").textContent = tr(
    "Una ronda determina el reparto completo. Puedes contrastar la firma y el valor con el registro público.",
    "One round determines the entire deal. Compare its signature and value with the public record.",
  );
  $("draws-title").textContent = tr("Explorar la mano", "Explore the hand");
  $("draws-intro").textContent = tr(
    "Selecciona un paso, una ficha, un asiento o una jugada para ver los valores reconstruidos.",
    "Select a step, tile, seat or move to inspect the reconstructed values.",
  );
  $("chain-evidence").append(
    proofValues([
      [tr("Compromiso", "Commitment"), d.commit],
      [tr("Petición", "Request"), e.receipt.id],
      [tr("Contexto", "Context"), e.receipt.request.context],
      ["VerifRand", e.result],
      [tr("Secreto revelado", "Revealed secret"), e.secret],
      [tr("Semilla de mezcla", "Shuffle seed"), e.seed],
    ]),
  );
  function picker(id, title, items, label, rows) {
    const card = make("article", undefined, "evidence-card round-picker");
    const select = make("select");
    select.id = id;
    const caption = make("label", title);
    caption.htmlFor = id;
    items.forEach((v, i) => select.append(make("option", label(v, i))));
    const panel = make("div");
    function refresh() {
      panel.replaceChildren(
        proofValues(rows(items[select.selectedIndex], select.selectedIndex)),
      );
    }
    card.append(caption, select, panel);
    $("draws-grid").append(card);
    select.addEventListener("change", refresh);
    refresh();
  }
  picker(
    "shuffle-step",
    tr("Mezcla Fisher–Yates", "Fisher–Yates shuffle"),
    e.swaps,
    (_, i) => tr("Paso ", "Step ") + (i + 1),
    (s) => [
      [
        tr("Posiciones (desde 1)", "Positions (one-based)"),
        [s.i + 1, s.j + 1].join(" ↔ "),
      ],
      [tr("Antes", "Before"), tiles(s.before)],
      [tr("Después", "After"), tiles([...s.before].reverse())],
    ],
  );
  picker(
    "deal-position",
    tr("Ficha repartida", "Dealt tile"),
    e.order,
    (c, i) => i + 1 + " · " + tile(c),
    (c, i) => [
      [tr("Ficha", "Tile"), tile(c)],
      [tr("Destino", "Recipient"), seat(i % 4)],
      [tr("Vuelta de reparto", "Deal rotation"), 1 + Math.floor(i / 4)],
    ],
  );
  picker(
    "deal-seat",
    tr("Mano por asiento", "Hand by seat"),
    e.remaining,
    (_, i) => seat(i),
    (hand, i) => [
      [
        tr("Mano inicial", "Opening hand"),
        tiles(e.order.filter((_, k) => k % 4 === i)),
      ],
      [tr("Fichas restantes", "Remaining tiles"), tiles(hand)],
      [tr("Puntos restantes", "Remaining points"), d.scores[i]],
    ],
  );
  picker(
    "game-turn",
    tr("Turno", "Turn"),
    e.turns,
    (s, i) =>
      i +
      1 +
      " · " +
      seat(s.seat) +
      " · " +
      (s.tile ? tile(s.tile) : tr("Pasa", "Pass")),
    (s) => [
      [tr("Mano antes", "Hand before"), tiles(s.before)],
      [tr("Extremos antes", "Ends before"), s.ends.join(" · ") || "—"],
      [tr("Legales al inicio", "Legal at start"), tiles(s.options.L)],
      [tr("Legales al final", "Legal at end"), tiles(s.options.R)],
      [
        tr("Elección", "Choice"),
        s.tile
          ? tile(s.tile) +
            " · " +
            (s.side === "L" ? tr("Inicio", "Start") : tr("Final", "End"))
          : tr("Pase obligado", "Forced pass"),
      ],
      [tr("Extremos después", "Ends after"), s.new_ends.join(" · ")],
      [tr("Mano después", "Hand after"), tiles(s.after)],
      [tr("Pases seguidos", "Consecutive passes"), s.passes],
    ],
  );
  for (const [title, body] of [
    [
      t.proven,
      tr(
        "La firma, los 27 pasos de mezcla, la propiedad de las fichas y la legalidad del historial coinciden con el resultado.",
        "The signature, 27 shuffle steps, tile ownership and legal replay agree with the result.",
      ),
    ],
    [
      t.limits,
      tr(
        "El servidor conoce las manos. El archivo por sí solo no acredita la identidad de quien jugó, cuándo se observó el compromiso ni si se descartaron otras partidas.",
        "The server knows the hands. The file alone cannot establish player identity, commitment observation time or whether other games were discarded.",
      ),
    ],
  ]) {
    const box = make("div");
    box.append(make("h3", title), make("p", body));
    $("evidence-trust").append(box);
  }
}
