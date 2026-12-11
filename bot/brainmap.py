"""
« Le cerveau du bot » : une page HTML générée depuis bot.db.

On y voit, pour chaque perso adverse, ce que le bot a appris : les attaques qu'il connaît (démarrage,
portée, dégâts), les choix qui marchent ou pas dans chaque situation, tes habitudes, et l'historique
des matchs. La page est autonome (aucun fichier ni site externe) et se régénère à chaque ouverture.
"""

from __future__ import annotations

import json
import webbrowser
from pathlib import Path
from typing import Dict

from . import constants as S
from .characters import NAMES

MOVES = {
    S.ATTACK: "Jab", S.ATTACK_100: "Rafale", S.ATTACK_DASH: "Attaque en course", S.ATTACK_S3: "Tilt avant",
    S.ATTACK_HI3: "Tilt haut", S.ATTACK_LW3: "Tilt bas", S.ATTACK_S4: "Smash avant", S.ATTACK_HI4: "Smash haut",
    S.ATTACK_LW4: "Smash bas", S.ATTACK_AIR: "Aériens", S.SPECIAL_N: "Spécial neutre",
    S.SPECIAL_S: "Spécial côté", S.SPECIAL_HI: "Spécial haut", S.SPECIAL_LW: "Spécial bas",
    S.CATCH: "Chope", S.CATCH_DASH: "Chope en course", S.CATCH_TURN: "Chope arrière",
    S.CATCH_ATTACK: "Coup pendant la chope",
}

CONTEXTS = {
    "approche": "Approche (à distance)", "proche": "Au corps à corps", "hors_bouclier": "Hors bouclier",
    "projection": "Projection", "projection_tue": "Projection pour tuer", "punition": "Punition",
    "punition_tue": "Punition pour tuer", "rebord_adv": "Piège quand tu es au rebord",
    "rebord_bot": "Sortie du rebord", "remontee": "Remontée",
}

OPTIONS = {
    "aerial": "aérien", "dash_grab": "chope en course", "wait": "attendre", "walk": "marcher",
    "dash_back": "reculer", "dash_dance": "dash dance", "rar": "demi-tour + arrière", "jc_usmash": "smash haut en saut",
    "taunt": "provoquer", "jab": "jab", "ftilt": "tilt avant", "dtilt": "tilt bas", "grab": "chope", "nair": "nair",
    "double_nair": "double nair", "ff_dair": "dair rapide", "chope": "chope", "haut_b": "haut + B", "garder": "garder le bouclier",
    "vers_le_bord": "vers le bord", "arriere": "en arrière", "haut": "en haut", "bas": "en bas", "smash": "smash",
    "tilt": "tilt", "bouclier": "bouclier", "esquive": "esquive", "roulade": "roulade", "saut": "saut",
    "pres": "près du rebord", "loin": "loin du rebord",
}


def move_name(status: int) -> str:
    return MOVES.get(status, f"Coup spécial (état {status})")


def char_name(kind: int) -> str:
    return NAMES.get(kind, f"Perso {kind}")


def context_name(ctx: str) -> str:
    if ctx.startswith("defense:"):
        return "Défense contre : " + move_name(int(ctx.split(":")[1]))
    return CONTEXTS.get(ctx, ctx)


def collect(db) -> Dict:
    """Tout ce qu'il faut à la page, lu dans la base."""
    chars: Dict[int, Dict] = {}

    def char(kind: int) -> Dict:
        return chars.setdefault(kind, {"kind": kind, "name": char_name(kind), "attacks": [], "learned": {},
                                       "experience": 0})

    for key, startup, front, back, up, down, damage, seen in db._read(
            "SELECT cle, startup, front, back, up, down, damage, seen FROM attaques"):
        kind, status = (int(x) for x in key.split(":"))
        c = char(kind)
        c["attacks"].append({"move": move_name(status), "startup": round(startup, 1), "front": round(front, 1),
                             "back": round(back, 1), "up": round(up, 1), "damage": round(damage, 1), "seen": seen})
        c["experience"] += seen

    general: Dict[str, list] = {}
    for ctx, opt, q, n in db._read("SELECT context, option, q, n FROM options"):
        base, _, k = ctx.partition("|k")
        entry = {"option": OPTIONS.get(opt, opt), "q": round(q, 2), "n": n}
        if k:
            c = char(int(k))
            c["learned"].setdefault(context_name(base), []).append(entry)
            c["experience"] += n
        else:
            general.setdefault(context_name(base), []).append(entry)

    for c in chars.values():
        c["attacks"].sort(key=lambda a: a["startup"])
        for opts in c["learned"].values():
            opts.sort(key=lambda o: -o["q"])
    for opts in general.values():
        opts.sort(key=lambda o: -o["q"])

    habits = {}
    for cat, opt, total in db._read("SELECT categorie, option, total FROM habitudes"):
        habits.setdefault(cat, []).append({"option": opt, "total": total})
    for v in habits.values():
        v.sort(key=lambda h: -h["total"])

    matches = [{"date": d, "you": y, "bot": b, "winner": w, "level": lv, "dmg_you": dy, "dmg_bot": dbt}
               for d, y, b, w, lv, dy, dbt in db._read(
                   "SELECT date, ton_perso, perso_bot, vainqueur, niveau, degats_toi, degats_bot FROM matchs ORDER BY id")]
    return {"summary": db.summary(), "chars": sorted(chars.values(), key=lambda c: -c["experience"]),
            "general": general, "habits": habits, "matches": matches}


def render(data: Dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.replace("__DATA__", payload)


def open_brain(db, folder: Path) -> Path:
    path = folder / "cerveau.html"
    path.write_text(render(collect(db)), encoding="utf-8")
    webbrowser.open(path.as_uri())
    return path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Le cerveau du bot</title>
<style>
  .viz-root {
    color-scheme: light;
    --surface-0: #f6f6f4; --surface-1: #ffffff; --line: #e4e4e0; --grid: #ececea;
    --text-primary: #191919; --text-secondary: #666666;
    --bot: #257de0; --you: #f47230; --good: #257de0; --bad: #ec4647; --neutral: #efefef;
    --accent: #257de0;
  }
  @media (prefers-color-scheme: dark) {
    :root:where(:not([data-theme="light"])) .viz-root {
      color-scheme: dark;
      --surface-0: #111111; --surface-1: #191919; --line: #2c2c2c; --grid: #262626;
      --text-primary: #efefef; --text-secondary: #9c9c9c;
      --bot: #338ced; --you: #e76624; --good: #338ced; --bad: #eb6263; --neutral: #383838;
      --accent: #338ced;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; font: 14px/1.45 "Segoe UI", system-ui, sans-serif; }
  .viz-root { background: var(--surface-0); color: var(--text-primary); min-height: 100vh; padding: 28px 32px 60px; }
  h1 { font-size: 26px; margin: 0 0 4px; letter-spacing: -0.01em; }
  h2 { font-size: 17px; margin: 0 0 12px; }
  h3 { font-size: 14px; margin: 18px 0 8px; color: var(--text-secondary); font-weight: 600; }
  .sub { color: var(--text-secondary); margin: 0 0 22px; max-width: 760px; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 22px; }
  .tile { background: var(--surface-1); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; }
  .tile .v { font-size: 28px; font-weight: 650; font-variant-numeric: tabular-nums; }
  .tile .l { color: var(--text-secondary); font-size: 12.5px; }
  .card { background: var(--surface-1); border: 1px solid var(--line); border-radius: 12px; padding: 18px 20px; margin-bottom: 18px; }
  .row { display: grid; grid-template-columns: minmax(0, 380px) minmax(0, 1fr); gap: 18px; align-items: start; }
  @media (max-width: 980px) { .row { grid-template-columns: minmax(0, 1fr); } }
  .scroll { overflow-x: auto; }
  .viz-root { overflow-x: hidden; }
  .empty { color: var(--text-secondary); font-style: italic; padding: 8px 0; }
  table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); }
  th { color: var(--text-secondary); font-weight: 600; font-size: 12.5px; }
  td.n, th.n { text-align: right; }
  .bars { display: grid; grid-template-columns: 150px 1fr 74px; gap: 4px 10px; align-items: center; }
  .bars .lab { color: var(--text-primary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .bars .val { color: var(--text-secondary); font-size: 12.5px; text-align: right; font-variant-numeric: tabular-nums; }
  .track { position: relative; height: 16px; }
  .track .mid { position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--text-secondary); opacity: .5; }
  .bar { position: absolute; top: 3px; height: 10px; }
  .bar.pos { border-radius: 0 4px 4px 0; background: var(--good); }
  .bar.neg { border-radius: 4px 0 0 4px; background: var(--bad); }
  .bar.one { left: 0; border-radius: 0 4px 4px 0; background: var(--accent); }
  .ctx { margin-bottom: 14px; }
  .legend { display: flex; gap: 16px; color: var(--text-secondary); font-size: 12.5px; margin: 0 0 10px; flex-wrap: wrap; }
  .sw { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; vertical-align: -1px; }
  #brain svg { width: 100%; height: auto; display: block; }
  .node { cursor: pointer; }
  .node circle { stroke: var(--surface-1); stroke-width: 2px; }
  .node text { fill: var(--text-primary); font-size: 11.5px; pointer-events: none; }
  .node.sel circle { stroke: var(--text-primary); stroke-width: 3px; }
  .link { stroke: var(--line); stroke-width: 1.5px; }
  select { font: inherit; padding: 6px 8px; border-radius: 8px; border: 1px solid var(--line);
           background: var(--surface-1); color: var(--text-primary); }
  .tip { position: fixed; pointer-events: none; background: var(--surface-1); color: var(--text-primary);
         border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; font-size: 12.5px;
         box-shadow: 0 6px 20px rgba(0,0,0,.18); display: none; z-index: 10; }
  .hit { fill: transparent; }
  .axis text { fill: var(--text-secondary); font-size: 11px; }
  .axis line { stroke: var(--grid); }
</style>
</head>
<body>
<div class="viz-root">
  <h1>Le cerveau du bot</h1>
  <p class="sub">Tout ce qu'il a appris en jouant contre toi. Il progresse à chaque match : cette page se met à jour
  chaque fois que tu l'ouvres depuis le bot.</p>

  <div class="tiles" id="tiles"></div>

  <div class="row">
    <div class="card" id="brain"><h2>Persos qu'il connaît</h2><div id="brain-svg"></div>
      <p class="legend">Plus un perso est gros, plus le bot a d'expérience contre lui. Clique pour voir le détail.</p></div>
    <div class="card"><h2>Progression : bot contre toi</h2><div id="trend"></div></div>
  </div>

  <div class="card">
    <h2 style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">Contre <select id="pick"></select></h2>
    <div class="row">
      <div><h3>Ce qu'il a appris dans ce matchup</h3>
        <p class="legend"><span><span class="sw" style="background:var(--good)"></span>ça marche (score +)</span>
        <span><span class="sw" style="background:var(--bad)"></span>ça ne marche pas (score −)</span>
        <span>essais entre parenthèses</span></p>
        <div id="learned"></div></div>
      <div><h3>Ses attaques que le bot connaît</h3><div id="attacks"></div></div>
    </div>
  </div>

  <div class="row">
    <div class="card"><h2>Tes habitudes</h2><div id="habits"></div></div>
    <div class="card"><h2>Ce qu'il sait contre tout le monde</h2><div id="general"></div></div>
  </div>

  <div class="card"><h2>Historique des matchs</h2><div id="history"></div></div>
</div>
<div class="tip" id="tip"></div>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const tip = $("tip");
function showTip(e, html) { tip.innerHTML = html; tip.style.display = "block";
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 240) + "px"; tip.style.top = (e.clientY + 14) + "px"; }
function hideTip() { tip.style.display = "none"; }

// ---- tuiles
const s = D.summary;
const tiles = [[s.matchs, "matchs joués"], [s.victoires_bot + " – " + s.victoires_toi, "victoires bot – toi"],
               [s.attaques, "attaques connues"], [s.essais, "décisions apprises"], [D.chars.length, "persos rencontrés"]];
$("tiles").innerHTML = tiles.map(([v, l]) => `<div class="tile"><div class="v">${esc(v)}</div><div class="l">${l}</div></div>`).join("");

// ---- barres (score appris : divergent autour de 0)
function scoreBars(opts) {
  const max = Math.max(1, ...opts.map(o => Math.abs(o.q)));
  return `<div class="bars">` + opts.map(o => {
    const w = Math.abs(o.q) / max * 50;
    const bar = o.q >= 0 ? `<div class="bar pos" style="left:50%;width:${w}%"></div>`
                         : `<div class="bar neg" style="left:${50 - w}%;width:${w}%"></div>`;
    return `<div class="lab" title="${esc(o.option)}">${esc(o.option)}</div>
            <div class="track" data-tip="${esc(o.option)} : score ${o.q >= 0 ? "+" : ""}${o.q} sur ${o.n} essais"><div class="mid"></div>${bar}</div>
            <div class="val">${o.q >= 0 ? "+" : ""}${o.q.toFixed(2)} (${o.n})</div>`;
  }).join("") + `</div>`;
}
function countBars(items) {
  const max = Math.max(1, ...items.map(i => i.total));
  return `<div class="bars">` + items.map(i => `<div class="lab">${esc(i.option)}</div>
    <div class="track" data-tip="${esc(i.option)} : ${i.total} fois"><div class="bar one" style="width:${i.total / max * 100}%"></div></div>
    <div class="val">${i.total}</div>`).join("") + `</div>`;
}
function learnedBlock(learned) {
  const keys = Object.keys(learned);
  if (!keys.length) return `<div class="empty">Rien encore : il faut jouer contre ce perso.</div>`;
  return keys.sort().map(k => `<div class="ctx"><h3>${esc(k)}</h3>${scoreBars(learned[k])}</div>`).join("");
}

// ---- le cerveau : un nœud par perso, taille = expérience
function drawBrain(sel) {
  const W = 380, H = 330, cx = W / 2, cy = H / 2;
  const cs = D.chars.slice(0, 24);
  if (!cs.length) { $("brain-svg").innerHTML = `<div class="empty">Aucun perso rencontré pour l'instant.</div>`; return; }
  const maxE = Math.max(1, ...cs.map(c => c.experience));
  let out = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Persos connus du bot">`;
  const pts = cs.map((c, i) => {
    const a = i / cs.length * Math.PI * 2 - Math.PI / 2, r = cs.length === 1 ? 0 : 104;
    return { c, x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r * 0.86, rad: 7 + 15 * Math.sqrt(c.experience / maxE) };
  });
  pts.forEach(p => out += `<line class="link" x1="${cx}" y1="${cy}" x2="${p.x}" y2="${p.y}"/>`);
  out += `<circle cx="${cx}" cy="${cy}" r="20" fill="var(--bot)"/><text x="${cx}" y="${cy + 4}" text-anchor="middle" fill="#fff" font-size="11.5" font-weight="600">BOT</text>`;
  pts.forEach(p => {
    const below = p.y >= cy;
    out += `<g class="node${p.c.kind === sel ? " sel" : ""}" data-kind="${p.c.kind}"
      data-tip="${esc(p.c.name)} : ${p.c.attacks.length} attaques connues, ${p.c.experience} expériences">
      <circle cx="${p.x}" cy="${p.y}" r="${p.rad}" fill="var(--you)"/>
      <circle class="hit" cx="${p.x}" cy="${p.y}" r="${p.rad + 8}"/>
      <text x="${p.x}" y="${below ? p.y + p.rad + 15 : p.y - p.rad - 9}" text-anchor="middle">${esc(p.c.name)}</text></g>`;
  });
  $("brain-svg").innerHTML = out + `</svg>`;
  $("brain-svg").querySelectorAll(".node").forEach(n => n.addEventListener("click", () => select(+n.dataset.kind)));
}

// ---- tendance : % de victoires du bot (moyenne glissante sur 5 matchs)
function drawTrend() {
  const m = D.matches;
  if (m.length < 2) { $("trend").innerHTML = `<div class="empty">La courbe apparaît après 2 matchs (${m.length} pour l'instant).</div>`; return; }
  const pts = m.map((_, i) => { const w = m.slice(Math.max(0, i - 4), i + 1);
    return w.filter(x => x.winner === "bot").length / w.length * 100; });
  const W = 560, H = 230, L = 40, R = 14, T = 12, B = 28;
  const x = i => L + i / (pts.length - 1) * (W - L - R), y = v => T + (100 - v) / 100 * (H - T - B);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Pourcentage de victoires du bot" style="width:100%;height:auto">`;
  [0, 50, 100].forEach(v => svg += `<g class="axis"><line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v} %</text></g>`);
  svg += `<g class="axis"><text x="${L}" y="${H - 8}">match 1</text><text x="${W - R}" y="${H - 8}" text-anchor="end">match ${pts.length}</text></g>`;
  svg += `<path d="${pts.map((v, i) => (i ? "L" : "M") + x(i) + " " + y(v)).join(" ")}" fill="none" stroke="var(--bot)" stroke-width="2" stroke-linejoin="round"/>`;
  svg += `<line id="xh" y1="${T}" y2="${H - B}" stroke="var(--text-secondary)" stroke-width="1" style="display:none"/>`;
  svg += `<circle id="xd" r="4.5" fill="var(--bot)" stroke="var(--surface-1)" stroke-width="2" style="display:none"/>`;
  const last = pts[pts.length - 1];
  svg += `<text x="${x(pts.length - 1) - 4}" y="${last > 85 ? y(last) + 18 : y(last) - 8}" text-anchor="end" fill="var(--text-primary)" font-size="12">${Math.round(pts[pts.length - 1])} % (5 derniers)</text>`;
  svg += `<rect id="ov" x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent"/></svg>`;
  $("trend").innerHTML = svg + `<p class="legend">Part des victoires du bot sur ses 5 derniers matchs. Si la courbe monte, il progresse.</p>`;
  const svgEl = $("trend").querySelector("svg"), ov = $("ov"), xh = $("xh"), xd = $("xd");
  ov.addEventListener("mousemove", e => {
    const r = svgEl.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
    const i = Math.max(0, Math.min(pts.length - 1, Math.round((px - L) / (W - L - R) * (pts.length - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.style.display = "";
    xd.setAttribute("cx", x(i)); xd.setAttribute("cy", y(pts[i])); xd.style.display = "";
    const mm = m[i];
    showTip(e, `<b>Match ${i + 1}</b> · ${esc(mm.date)}<br>toi : ${esc(mm.you)} – bot : ${esc(mm.bot)}<br>vainqueur : <b>${esc(mm.winner)}</b><br>victoires du bot (5 derniers) : ${Math.round(pts[i])} %`);
  });
  ov.addEventListener("mouseleave", () => { xh.style.display = "none"; xd.style.display = "none"; hideTip(); });
}

// ---- détail d'un perso
function select(kind) {
  const c = D.chars.find(c => c.kind === kind);
  $("pick").value = kind;
  drawBrain(kind);
  if (!c) return;
  $("learned").innerHTML = learnedBlock(c.learned);
  $("attacks").innerHTML = c.attacks.length ? `<div class="scroll"><table><thead><tr><th>Attaque</th><th class="n">sort à la frame</th>
    <th class="n">portée devant</th><th class="n">derrière</th><th class="n">en haut</th><th class="n">dégâts</th><th class="n">vue</th></tr></thead><tbody>` +
    c.attacks.map(a => `<tr><td>${esc(a.move)}</td><td class="n">${a.startup}</td><td class="n">${a.front}</td><td class="n">${a.back}</td>
      <td class="n">${a.up}</td><td class="n">${a.damage} %</td><td class="n">${a.seen}×</td></tr>`).join("") + `</tbody></table></div>`
    : `<div class="empty">Aucune attaque vue pour l'instant.</div>`;
  bindTips();
}

// ---- habitudes, général, historique
const hab = D.habits, habNames = { rebord: "Au rebord", defense: "En défense" };
$("habits").innerHTML = Object.keys(hab).length ? Object.keys(hab).map(k => `<h3>${habNames[k] || esc(k)}</h3>${countBars(hab[k])}`).join("")
  : `<div class="empty">Pas encore assez de matchs pour connaître tes habitudes.</div>`;
$("general").innerHTML = learnedBlock(D.general);
$("history").innerHTML = D.matches.length ? `<div class="scroll"><table><thead><tr><th>Date</th><th>Toi</th><th>Bot</th><th>Vainqueur</th>
  <th class="n">tes dégâts</th><th class="n">ses dégâts</th><th>Niveau</th></tr></thead><tbody>` +
  D.matches.slice().reverse().map(m => `<tr><td>${esc(m.date)}</td><td>${esc(m.you)}</td><td>${esc(m.bot)}</td>
    <td><span class="sw" style="background:var(${m.winner === "bot" ? "--bot" : m.winner === "toi" ? "--you" : "--neutral"})"></span>${esc(m.winner)}</td>
    <td class="n">${Math.round(m.dmg_you)} %</td><td class="n">${Math.round(m.dmg_bot)} %</td><td>${esc(m.level)}</td></tr>`).join("") + `</tbody></table></div>`
  : `<div class="empty">Aucun match enregistré pour l'instant.</div>`;

function bindTips() {
  document.querySelectorAll("[data-tip]").forEach(el => {
    if (el._t) return; el._t = 1;
    el.addEventListener("mousemove", e => showTip(e, esc(el.dataset.tip)));
    el.addEventListener("mouseleave", hideTip);
  });
}

$("pick").innerHTML = D.chars.length ? D.chars.map(c => `<option value="${c.kind}">${esc(c.name)}</option>`).join("")
  : `<option>aucun perso encore</option>`;
$("pick").addEventListener("change", e => select(+e.target.value));
drawTrend();
if (D.chars.length) select(D.chars[0].kind); else { drawBrain(-1); $("learned").innerHTML = learnedBlock({}); $("attacks").innerHTML = `<div class="empty">Joue un match pour remplir le cerveau.</div>`; }
bindTips();
</script>
</body>
</html>
"""
