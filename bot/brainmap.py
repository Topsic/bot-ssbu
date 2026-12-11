"""
« Le cerveau du bot » : une page HTML générée depuis bot.db.

On y voit, pour chaque perso adverse, ce que le bot a appris : les attaques qu'il connaît (démarrage,
portée, dégâts), les choix qui marchent ou pas dans chaque situation, tes habitudes, et l'historique
des matchs. La page est autonome (aucun fichier ni site externe) et se régénère à chaque ouverture.
"""

from __future__ import annotations

import base64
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
    "touche": "Coups qui te touchent vraiment",
}

OPTIONS = {
    "aerial": "aérien", "dash_grab": "chope en course", "wait": "attendre", "walk": "marcher",
    "dash_back": "reculer", "dash_dance": "dash dance", "rar": "demi-tour + arrière", "jc_usmash": "smash haut en saut",
    "taunt": "provoquer", "jab": "jab", "ftilt": "tilt avant", "dtilt": "tilt bas", "grab": "chope", "nair": "nair",
    "double_nair": "double nair", "ff_dair": "dair rapide", "chope": "chope", "haut_b": "haut + B", "garder": "garder le bouclier",
    "vers_le_bord": "vers le bord", "arriere": "en arrière", "haut": "en haut", "bas": "en bas", "smash": "smash",
    "tilt": "tilt", "bouclier": "bouclier", "esquive": "esquive", "roulade": "roulade", "saut": "saut",
    "pres": "près du rebord", "loin": "loin du rebord",
    "utilt": "tilt haut", "fsmash": "smash avant", "usmash": "smash haut", "dsmash": "smash bas",
    "dash_attack": "attaque en course", "fair": "fair", "bair": "bair", "uair": "uair", "dair": "dair",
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
        if "|k" in cat:
            continue                      # habitudes par perso : servent au bot, la page montre l'ensemble
        habits.setdefault(cat, []).append({"option": opt, "total": total})

    # pourquoi il perd ses vies, et ses remontées (les 200 dernières vies, les 200 dernières remontées)
    causes = {"remontee_ratee": "Remontée ratée", "coupe_hors_scene": "Coupé hors de la scène",
              "ejecte": "Éjecté par un coup", "autodestruction": "Tombé tout seul"}
    deaths = [{"option": causes.get(c, c), "total": n} for c, n in db.death_causes("bot").most_common()]
    rec = db._read("SELECT outils, reussie FROM remontees WHERE reussie IS NOT NULL ORDER BY rowid DESC LIMIT 200")
    recovery = {"ok": sum(1 for _, ok in rec if ok), "total": len(rec)}
    for v in habits.values():
        v.sort(key=lambda h: -h["total"])

    matches = [{"date": d, "you": y, "bot": b, "winner": w, "level": lv, "dmg_you": dy, "dmg_bot": dbt}
               for d, y, b, w, lv, dy, dbt in db._read(
                   "SELECT date, ton_perso, perso_bot, vainqueur, niveau, degats_toi, degats_bot FROM matchs ORDER BY id")]

    # bilan par perso : contre quel perso le bot gagne, avec quel perso il gagne
    def records(field: str) -> Dict[str, Dict]:
        out: Dict[str, Dict] = {}
        for m in matches:
            r = out.setdefault(m[field], {"name": m[field], "played": 0, "bot": 0, "you": 0})
            r["played"] += 1
            r["bot"] += m["winner"] == "bot"
            r["you"] += m["winner"] == "toi"
        for r in out.values():
            r["rate"] = round(r["bot"] / r["played"] * 100)
        return out

    vs_you = records("you")          # clé : ton perso
    with_bot = records("bot")        # clé : le perso du bot
    for c in chars.values():
        c["record"] = vs_you.get(c["name"])
    return {"summary": db.summary(), "chars": sorted(chars.values(), key=lambda c: -c["experience"]),
            "general": general, "habits": habits, "matches": matches,
            "deaths": deaths, "recovery": recovery,
            "vs_you": sorted(vs_you.values(), key=lambda r: (-r["rate"], -r["played"])),
            "with_bot": sorted(with_bot.values(), key=lambda r: (-r["rate"], -r["played"]))}


FONTS = Path(__file__).parent / "assets" / "fonts"


def _font_faces() -> str:
    """La police est intégrée dans la page : elle s'affiche même sans internet."""
    css = []
    for weight in (400, 700):
        f = FONTS / f"chakra-petch-{weight}-latin.woff2"
        if f.exists():
            data = base64.b64encode(f.read_bytes()).decode()
            css.append(f'@font-face {{ font-family: "Chakra Petch"; font-weight: {weight}; font-display: swap; '
                       f'src: url(data:font/woff2;base64,{data}) format("woff2"); }}')
    return "\n".join(css)


def render(data: Dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.replace("/*__FONTS__*/", _font_faces()).replace("__DATA__", payload)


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
<meta name="color-scheme" content="dark">
<title>Le cerveau du bot</title>
<style>
/*__FONTS__*/
:root {
  color-scheme: dark;
  --bg: #0d0f13; --panel: #14171d; --panel-2: #1a1e25; --line: #262b34; --grid: #20242c;
  --text: #e9ebee; --text-2: #a3aab4; --text-3: #7b838e;
  --bot: #338ced; --you: #e76624; --good: #338ced; --bad: #eb6263; --neutral: #4a505a;
  --focus: #8fc1ff;
  --display: "Chakra Petch", "Segoe UI", sans-serif;
  --body: "Segoe UI", system-ui, sans-serif;
}
* { box-sizing: border-box; }
html { background: var(--bg); scrollbar-color: #343a44 var(--bg); }
::selection { background: #2b5a91; color: #fff; }
::-webkit-scrollbar { width: 12px; height: 12px; }
::-webkit-scrollbar-track { background: var(--bg); }
::-webkit-scrollbar-thumb { background: #343a44; border-radius: 6px; border: 3px solid var(--bg); }
body { margin: 0; color: var(--text); font: 15px/1.5 var(--body); -webkit-font-smoothing: antialiased; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; border-radius: 4px; }
.wrap { max-width: 1240px; margin: 0 auto; padding: 44px 32px 80px; }
.num, td.n, .val { font-variant-numeric: tabular-nums; }

/* en-tête */
header { display: flex; justify-content: space-between; align-items: flex-end; gap: 24px; flex-wrap: wrap; margin-bottom: 36px; }
h1 { font: 700 44px/1 var(--display); margin: 0 0 12px; letter-spacing: -0.01em; }
.verdict { margin: 0; color: var(--text-2); font-size: 16px; max-width: 62ch; }
.verdict b { color: var(--text); font-weight: 600; }
.score { display: flex; align-items: baseline; gap: 14px; font-family: var(--display); }
.score .side { text-align: center; }
.score .big { font-size: 54px; font-weight: 700; line-height: 1; }
.score .who { font-size: 13px; color: var(--text-2); letter-spacing: .04em; text-transform: uppercase; }
.score .dash { font-size: 34px; color: var(--text-3); }
.bot-c { color: var(--bot); } .you-c { color: var(--you); }
.facts { display: flex; gap: 8px 26px; flex-wrap: wrap; color: var(--text-2); margin: 14px 0 0; font-size: 14px; }
.facts b { color: var(--text); font-family: var(--display); font-size: 17px; margin-right: 4px; }

h2 { font: 700 20px/1.2 var(--display); margin: 0 0 6px; }
h3 { font: 600 14px/1.3 var(--body); color: var(--text-2); margin: 22px 0 10px; }
.hint { color: var(--text-3); font-size: 13px; margin: 0 0 16px; }
section { margin-top: 56px; }
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 22px 24px; }
.grid2 { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 24px; align-items: start; }
.grid2b { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 40px; align-items: start; }
@media (max-width: 960px) { .grid2, .grid2b { grid-template-columns: minmax(0, 1fr); } h1 { font-size: 34px; } }
.empty { color: var(--text-3); padding: 6px 0; }

/* cerveau */
#brain svg { width: 100%; height: auto; display: block; }
.link { stroke: var(--line); stroke-width: 1.5; transition: stroke .3s cubic-bezier(.16,1,.3,1); }
.link.on { stroke: #5b6472; }
.node { cursor: pointer; outline: none; }
.node circle.dot { stroke: var(--panel); stroke-width: 2.5; transition: r .35s cubic-bezier(.16,1,.3,1); }
.node .ring { fill: none; stroke: var(--text); stroke-width: 2; opacity: 0; transition: opacity .25s; }
.node.sel .ring, .node:focus-visible .ring { opacity: 1; }
.node text { fill: var(--text-2); font: 13px var(--body); pointer-events: none; }
@media (max-width: 600px) { .node text { font-size: 22px; } .core text { font-size: 20px; } }
.node.sel text { fill: var(--text); font-weight: 600; }
.core text { font: 700 13px var(--display); fill: #fff; letter-spacing: .05em; }
.key { display: flex; gap: 18px; flex-wrap: wrap; color: var(--text-2); font-size: 13px; margin-top: 12px; }
.sw { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; vertical-align: 0; }

/* matchups */
.mu { display: grid; grid-template-columns: minmax(0, 1fr) 120px 92px; gap: 6px 14px; align-items: center; }
.mu .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mu .name button { all: unset; cursor: pointer; border-radius: 4px; }
.mu .name button:hover { color: #fff; text-decoration: underline; text-underline-offset: 3px; }
.mu .meta { color: var(--text-3); font-size: 12.5px; text-align: right; }
.rate { position: relative; height: 8px; background: var(--grid); border-radius: 4px; }
.rate i { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 4px; }
.rate .half { position: absolute; left: 50%; top: -3px; bottom: -3px; width: 1px; background: var(--text-3); }
.mu .pct { font-family: var(--display); font-weight: 700; text-align: right; }
.few { color: var(--text-3); font-size: 11.5px; margin-left: 6px; }

/* barres de décisions */
.bars { display: grid; grid-template-columns: minmax(110px, 160px) minmax(0, 1fr) 82px; gap: 5px 12px; align-items: center; }
.bars .lab { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bars .val { color: var(--text-2); font-size: 12.5px; text-align: right; }
.track { position: relative; height: 14px; }
.track .mid { position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--text-3); }
.bar { position: absolute; top: 3px; height: 8px; }
.bar.pos { border-radius: 0 4px 4px 0; background: var(--good); }
.bar.neg { border-radius: 4px 0 0 4px; background: var(--bad); }
.bar.one { left: 0; border-radius: 0 4px 4px 0; background: var(--bot); }
.ctx + .ctx { margin-top: 6px; }

/* détail d'un perso */
.who-head { display: flex; align-items: baseline; gap: 16px; flex-wrap: wrap; margin-bottom: 4px; }
.who-head h2 { font-size: 30px; margin: 0; }
.chip { font-size: 13px; color: var(--text-2); border: 1px solid var(--line); border-radius: 999px; padding: 3px 11px; }
.picker { display: flex; gap: 6px; flex-wrap: wrap; margin: 14px 0 26px; }
.picker button { font: 13px var(--body); color: var(--text-2); background: var(--panel); border: 1px solid var(--line);
  border-radius: 999px; padding: 5px 12px; cursor: pointer; transition: background .2s, color .2s, border-color .2s; }
.picker button:hover { color: var(--text); border-color: #3a414c; }
.picker button[aria-pressed="true"] { background: var(--text); color: var(--bg); border-color: var(--text); }

table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--line); }
th { color: var(--text-3); font-weight: 600; font-size: 12.5px; }
td.n, th.n { text-align: right; }
tbody tr:hover td { background: var(--panel-2); }
.scroll { overflow-x: auto; }
.more { font: 14px var(--body); color: var(--text); background: var(--panel); border: 1px solid var(--line); border-radius: 999px;
  padding: 7px 16px; cursor: pointer; margin-top: 14px; transition: border-color .2s; }
.more:hover { border-color: #3a414c; }
.res { display: inline-flex; align-items: center; gap: 6px; }

.tip { position: fixed; pointer-events: none; background: #20252d; color: var(--text); border: 1px solid #333a45;
  border-radius: 8px; padding: 8px 11px; font-size: 13px; box-shadow: 0 8px 24px rgba(0,0,0,.45); display: none; z-index: 10; max-width: 280px; }
.axis text { fill: var(--text-3); font: 11.5px var(--body); }
.axis line { stroke: var(--grid); }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Le cerveau du bot</h1>
      <p class="verdict" id="verdict"></p>
      <div class="facts" id="facts"></div>
    </div>
    <div class="score" id="score" aria-label="Score total"></div>
  </header>

  <div class="grid2">
    <div class="panel" id="brain">
      <h2>Qui il connaît</h2>
      <p class="hint">Un rond par perso que tu as joué. Plus il est gros, plus le bot a d'expérience contre lui.
      Clique dessus pour voir ce qu'il a appris.</p>
      <div id="brain-svg"></div>
      <div class="key"><span><span class="sw" style="background:var(--good)"></span>le bot gagne souvent</span>
        <span><span class="sw" style="background:var(--bad)"></span>tu gagnes souvent</span>
        <span><span class="sw" style="background:var(--neutral)"></span>pas encore de match</span></div>
    </div>
    <div>
      <h2>Ses meilleurs matchups</h2>
      <p class="hint">Les persos contre lesquels il gagne le plus.</p>
      <div id="best"></div>
      <h2 style="margin-top:30px">Ses pires matchups</h2>
      <p class="hint">Les persos qui lui posent problème : c'est là qu'il apprend le plus.</p>
      <div id="worst"></div>
    </div>
  </div>

  <section class="grid2b">
    <div>
      <h2>Ses meilleurs persos</h2>
      <p class="hint">Avec quel perso le bot gagne le plus contre toi.</p>
      <div id="withbot"></div>
    </div>
    <div>
      <h2>Sa progression <span class="bot-c" id="form"></span></h2>
      <p class="hint">Part de ses victoires sur ses 5 derniers matchs. Si la courbe monte, il progresse.</p>
      <div id="trend"></div>
    </div>
  </section>

  <section id="detail">
    <div class="who-head"><h2 id="d-name">Contre…</h2><span class="chip" id="d-record"></span></div>
    <div class="picker" id="picker" role="group" aria-label="Choisir un perso"></div>
    <div class="grid2b">
      <div><h2>Ce qu'il a appris dans ce matchup</h2>
        <p class="hint">Score de chaque choix : <span class="bot-c">bleu</span> ça marche contre toi,
        <span style="color:var(--bad)">rouge</span> ça ne marche pas. Entre parenthèses : nombre d'essais.</p>
        <div id="learned"></div></div>
      <div><h2>Ses attaques, mesurées</h2>
        <p class="hint">Ce que le bot a mesuré en les voyant : quand elles sortent et jusqu'où elles portent.</p>
        <div id="attacks"></div></div>
    </div>
  </section>

  <section class="grid2b">
    <div><h2>Tes habitudes</h2><p class="hint">Ce que tu fais le plus souvent. Le bot s'en sert pour te piéger.</p>
      <div id="habits"></div></div>
    <div><h2>Ce qu'il sait contre tout le monde</h2><p class="hint">Son expérience générale, utilisée contre un perso qu'il connaît peu.</p>
      <div id="general"></div></div>
  </section>

  <section><h2>Pourquoi il perd ses vies</h2>
    <p class="hint">Enregistré à chaque match. S'il rate souvent ses remontées, il devient plus prudent hors de la scène.</p>
    <div id="deaths"></div></section>

  <section><h2>Tous les matchs</h2><p class="hint">Du plus récent au plus ancien.</p><div id="history"></div></section>
</div>
<div class="tip" id="tip" role="tooltip"></div>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const tip = $("tip");
const showTip = (e, html) => { tip.innerHTML = html; tip.style.display = "block";
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 300) + "px"; tip.style.top = (e.clientY + 16) + "px"; };
const hideTip = () => tip.style.display = "none";
const rateColor = r => r == null ? "var(--neutral)" : r >= 50 ? "var(--good)" : "var(--bad)";
const when = d => { const m = /^(\d{4})-(\d\d)-(\d\d) (\d\d:\d\d)/.exec(d || ""); return m ? `${m[3]}/${m[2]} ${m[4]}` : esc(d); };
const plural = (n, w) => `${n} ${w}${n > 1 ? "s" : ""}`;

// ---------- en-tête
const s = D.summary, M = D.matches;
$("score").innerHTML = `<div class="side"><div class="big bot-c">${s.victoires_bot}</div><div class="who">bot</div></div>
  <div class="dash">–</div><div class="side"><div class="big you-c">${s.victoires_toi}</div><div class="who">toi</div></div>`;
let verdict;
if (!M.length) verdict = "Il n'a encore joué aucun match. Lance une partie : tout ce qu'il apprend apparaîtra ici.";
else {
  const last = M.slice(-5), w = last.filter(m => m.winner === "bot").length;
  const best = D.vs_you[0];
  verdict = `Sur ses ${plural(last.length, "dernier")} matchs, il en a gagné <b>${w}</b>.` +
    (best ? ` Son meilleur matchup : <b>contre ${esc(best.name)}</b> (${best.rate} % de victoires).` : "");
}
$("verdict").innerHTML = verdict;
$("facts").innerHTML = `<span><b>${s.matchs}</b>matchs</span><span><b>${s.attaques}</b>attaques mesurées</span>
  <span><b>${s.essais}</b>décisions testées</span><span><b>${D.chars.length}</b>persos rencontrés</span>`;

// ---------- matchups
function muList(rows, empty) {
  if (!rows.length) return `<div class="empty">${empty}</div>`;
  return `<div class="mu">` + rows.map(r => {
    const kind = (D.chars.find(c => c.name === r.name) || {}).kind;
    const name = kind != null ? `<button data-kind="${kind}">${esc(r.name)}</button>` : esc(r.name);
    return `<div class="name">${name}${r.played < 3 ? `<span class="few">peu de matchs</span>` : ""}</div>
      <div class="rate" data-tip="${esc(r.name)} : bot ${r.bot} – ${r.you} toi sur ${plural(r.played, "match")}">
        <i style="width:${r.rate}%;background:${rateColor(r.rate)}"></i><span class="half"></span></div>
      <div><span class="pct">${r.rate} %</span> <span class="meta">${r.played} m.</span></div>`;
  }).join("") + `</div>`;
}
const enough = D.vs_you.filter(r => r.played >= 1);
$("best").innerHTML = muList(enough.slice(0, 5), "Joue quelques matchs pour voir ses matchups.");
$("worst").innerHTML = muList(enough.slice().reverse().filter(r => r.rate < 50).slice(0, 5),
  enough.length ? "Aucun perso ne lui résiste pour l'instant." : "Joue quelques matchs pour voir ses matchups.");
$("withbot").innerHTML = muList(D.with_bot.slice(0, 8), "Aucun match encore.");

// ---------- le cerveau
function drawBrain(sel) {
  const cs = D.chars.slice(0, 28);
  if (!cs.length) { $("brain-svg").innerHTML = `<div class="empty">Aucun perso rencontré pour l'instant.</div>`; return; }
  const W = 520, H = 360, cx = W / 2, cy = H / 2;
  const maxE = Math.max(1, ...cs.map(c => c.experience));
  const ring = cs.length <= 10 ? [cs] : [cs.slice(0, 10), cs.slice(10)];
  const pts = [];
  ring.forEach((group, gi) => group.forEach((c, i) => {
    const a = i / group.length * Math.PI * 2 - Math.PI / 2 + gi * 0.3;
    const r = cs.length === 1 ? 0 : ring.length === 1 ? 128 : (gi ? 150 : 92);
    pts.push({ c, x: cx + Math.cos(a) * r * 1.3, y: cy + Math.sin(a) * r,
               rad: 10 + 20 * Math.sqrt(c.experience / maxE) });
  }));
  let out = `<svg viewBox="0 0 ${W} ${H}" role="group" aria-label="Persos connus du bot">`;
  pts.forEach(p => out += `<line class="link${p.c.kind === sel ? " on" : ""}" x1="${cx}" y1="${cy}" x2="${p.x}" y2="${p.y}"/>`);
  out += `<g class="core"><circle cx="${cx}" cy="${cy}" r="26" fill="var(--bot)"/><text x="${cx}" y="${cy + 4.5}" text-anchor="middle">BOT</text></g>`;
  pts.forEach(p => {
    const r = p.c.record, below = p.y >= cy - 2;
    const t = `${p.c.name} : ${p.c.attacks.length} attaques mesurées` + (r ? `, bot ${r.bot} – ${r.you} toi` : ", pas encore de match");
    out += `<g class="node${p.c.kind === sel ? " sel" : ""}" data-kind="${p.c.kind}" tabindex="0" role="button"
      aria-pressed="${p.c.kind === sel}" aria-label="${esc(t)}" data-tip="${esc(t)}">
      <circle class="ring" cx="${p.x}" cy="${p.y}" r="${p.rad + 5}"/>
      <circle class="dot" cx="${p.x}" cy="${p.y}" r="${p.rad}" fill="${rateColor(r ? r.rate : null)}"/>
      <circle cx="${p.x}" cy="${p.y}" r="${p.rad + 10}" fill="transparent"/>
      <text x="${p.x}" y="${below ? p.y + p.rad + 16 : p.y - p.rad - 9}" text-anchor="middle">${esc(p.c.name)}</text></g>`;
  });
  $("brain-svg").innerHTML = out + `</svg>`;
  $("brain-svg").querySelectorAll(".node").forEach(n => {
    n.addEventListener("click", () => select(+n.dataset.kind, true));
    n.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(+n.dataset.kind, true); } });
  });
}

// ---------- progression
function drawTrend() {
  if (M.length < 2) { $("trend").innerHTML = `<div class="empty">La courbe apparaît après 2 matchs (${M.length} pour l'instant).</div>`; return; }
  const pts = M.map((_, i) => { const w = M.slice(Math.max(0, i - 4), i + 1); return w.filter(x => x.winner === "bot").length / w.length * 100; });
  const W = 560, H = 240, L = 42, R = 16, T = 14, B = 30;
  const x = i => L + i / (pts.length - 1) * (W - L - R), y = v => T + (100 - v) / 100 * (H - T - B);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Victoires du bot, moyenne sur 5 matchs" style="width:100%;height:auto;display:block">`;
  [0, 50, 100].forEach(v => svg += `<g class="axis"><line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${v} %</text></g>`);
  svg += `<g class="axis"><text x="${L}" y="${H - 8}">1er match</text><text x="${W - R}" y="${H - 8}" text-anchor="end">match ${pts.length}</text></g>`;
  svg += `<path d="${pts.map((v, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1)).join(" ")}" fill="none" stroke="var(--bot)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  const last = pts[pts.length - 1];
  svg += `<circle cx="${x(pts.length - 1)}" cy="${y(last)}" r="4.5" fill="var(--bot)" stroke="var(--bg)" stroke-width="2"/>`;
  $("form").textContent = `· ${Math.round(last)} % maintenant`;
  svg += `<line id="xh" y1="${T}" y2="${H - B}" stroke="var(--text-3)" style="display:none"/>`;
  svg += `<circle id="xd" r="5" fill="var(--bot)" stroke="var(--bg)" stroke-width="2" style="display:none"/>`;
  svg += `<rect id="ov" x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent"/></svg>`;
  $("trend").innerHTML = svg;
  const el = $("trend").querySelector("svg"), ov = $("ov"), xh = $("xh"), xd = $("xd");
  ov.addEventListener("mousemove", e => {
    const r = el.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
    const i = Math.max(0, Math.min(pts.length - 1, Math.round((px - L) / (W - L - R) * (pts.length - 1))));
    xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.style.display = "";
    xd.setAttribute("cx", x(i)); xd.setAttribute("cy", y(pts[i])); xd.style.display = "";
    const m = M[i];
    showTip(e, `<b>Match ${i + 1}</b> · ${when(m.date)}<br>toi : ${esc(m.you)} · bot : ${esc(m.bot)}<br>vainqueur : <b>${esc(m.winner)}</b><br>forme du bot : ${Math.round(pts[i])} %`);
  });
  ov.addEventListener("mouseleave", () => { xh.style.display = "none"; xd.style.display = "none"; hideTip(); });
}

// ---------- barres
function scoreBars(opts) {
  const max = Math.max(1, ...opts.map(o => Math.abs(o.q)));
  return `<div class="bars">` + opts.map(o => {
    const w = Math.abs(o.q) / max * 50, sgn = o.q >= 0 ? "+" : "−";
    const bar = o.q >= 0 ? `<div class="bar pos" style="left:50%;width:${w}%"></div>` : `<div class="bar neg" style="left:${50 - w}%;width:${w}%"></div>`;
    return `<div class="lab" title="${esc(o.option)}">${esc(o.option)}</div>
      <div class="track" data-tip="${esc(o.option)} : score ${sgn}${Math.abs(o.q).toFixed(2)} après ${plural(o.n, "essai")}"><div class="mid"></div>${bar}</div>
      <div class="val">${sgn}${Math.abs(o.q).toFixed(2)} (${o.n})</div>`;
  }).join("") + `</div>`;
}
function countBars(items) {
  const max = Math.max(1, ...items.map(i => i.total)), tot = items.reduce((a, i) => a + i.total, 0);
  return `<div class="bars">` + items.map(i => `<div class="lab">${esc(i.option)}</div>
    <div class="track" data-tip="${esc(i.option)} : ${plural(i.total, "fois")}"><div class="bar one" style="width:${i.total / max * 100}%"></div></div>
    <div class="val">${Math.round(i.total / tot * 100)} %</div>`).join("") + `</div>`;
}
const learnedBlock = (l, empty) => { const k = Object.keys(l);
  return k.length ? k.sort().map(x => `<div class="ctx"><h3>${esc(x)}</h3>${scoreBars(l[x])}</div>`).join("") : `<div class="empty">${empty}</div>`; };

// ---------- détail
function select(kind, scroll) {
  const c = D.chars.find(c => c.kind === kind);
  drawBrain(kind);
  document.querySelectorAll("#picker button").forEach(b => b.setAttribute("aria-pressed", +b.dataset.kind === kind));
  if (!c) return;
  $("d-name").textContent = "Contre " + c.name;
  const r = c.record;
  $("d-record").textContent = r ? `bot ${r.bot} – ${r.you} toi · ${r.rate} % de victoires` : "pas encore de match contre ce perso";
  $("learned").innerHTML = learnedBlock(c.learned, "Rien encore : il faut jouer contre ce perso.");
  $("attacks").innerHTML = c.attacks.length ? `<div class="scroll"><table><thead><tr><th>Attaque</th><th class="n">sort à la frame</th>
    <th class="n">portée devant</th><th class="n">derrière</th><th class="n">en haut</th><th class="n">dégâts</th><th class="n">vue</th></tr></thead><tbody>` +
    c.attacks.map(a => `<tr><td>${esc(a.move)}</td><td class="n">${a.startup}</td><td class="n">${a.front}</td><td class="n">${a.back}</td>
      <td class="n">${a.up}</td><td class="n">${a.damage} %</td><td class="n">${a.seen}×</td></tr>`).join("") + `</tbody></table></div>`
    : `<div class="empty">Aucune attaque mesurée pour l'instant.</div>`;
  bindTips();
  if (scroll) $("detail").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

const habNames = { rebord: "Au rebord", defense: "En défense" };
$("habits").innerHTML = Object.keys(D.habits).length ? Object.keys(D.habits).map(k => `<h3>${habNames[k] || esc(k)}</h3>${countBars(D.habits[k])}`).join("")
  : `<div class="empty">Pas encore assez de matchs pour connaître tes habitudes.</div>`;
$("general").innerHTML = learnedBlock(D.general, "Rien encore : joue quelques matchs.");
const R = D.recovery || { ok: 0, total: 0 };
$("deaths").innerHTML = (D.deaths && D.deaths.length ? countBars(D.deaths)
  : `<div class="empty">Aucune vie perdue enregistrée pour l'instant.</div>`) +
  (R.total ? `<p class="hint">Remontées réussies : <b>${R.ok}</b> sur ${R.total} (${Math.round(R.ok / R.total * 100)} %).</p>` : "");
const res = w => `<span class="res"><span class="sw" style="background:${w === "bot" ? "var(--bot)" : w === "toi" ? "var(--you)" : "var(--neutral)"}"></span>${w === "bot" ? "bot" : w === "toi" ? "toi" : esc(w)}</span>`;
const histRows = (all) => M.slice().reverse().slice(0, all ? M.length : 15);
function drawHistory(all) {
$("history").innerHTML = M.length ? `<div class="scroll"><table><thead><tr><th>Date</th><th>Ton perso</th><th>Perso du bot</th><th>Vainqueur</th>
  <th class="n">tes dégâts</th><th class="n">ses dégâts</th><th>Niveau</th></tr></thead><tbody>` +
  histRows(all).map(m => `<tr><td>${when(m.date)}</td><td>${esc(m.you)}</td><td>${esc(m.bot)}</td><td>${res(m.winner)}</td>
    <td class="n">${Math.round(m.dmg_you)} %</td><td class="n">${Math.round(m.dmg_bot)} %</td><td>${esc(m.level)}</td></tr>`).join("") + `</tbody></table></div>` +
  (M.length > 15 && !all ? `<p><button class="more" id="more">Voir les ${M.length} matchs</button></p>` : "")
  : `<div class="empty">Aucun match enregistré pour l'instant.</div>`;
  const more = $("more"); if (more) more.addEventListener("click", () => drawHistory(true));
}
drawHistory(false);

function bindTips() {
  document.querySelectorAll("[data-tip]").forEach(el => {
    if (el._t) return; el._t = 1;
    el.addEventListener("mousemove", e => showTip(e, esc(el.dataset.tip)));
    el.addEventListener("mouseleave", hideTip);
  });
}
document.addEventListener("click", e => { const b = e.target.closest("button[data-kind]"); if (b) select(+b.dataset.kind, !b.closest("#picker")); });

$("picker").innerHTML = D.chars.map(c => `<button data-kind="${c.kind}" aria-pressed="false">${esc(c.name)}</button>`).join("");
drawTrend();
if (D.chars.length) select(D.chars[0].kind, false);
else { drawBrain(-1); $("d-name").textContent = "Détail par perso"; $("d-record").textContent = "joue un match pour le remplir";
  $("learned").innerHTML = learnedBlock({}, "Rien encore."); $("attacks").innerHTML = `<div class="empty">Aucune attaque mesurée pour l'instant.</div>`; }
bindTips();
</script>
</body>
</html>
"""
