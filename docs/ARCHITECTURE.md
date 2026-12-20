# Architecture du bot

Ce document répond au cahier des charges du projet. On y trouve l'arborescence, la façon dont les briques communiquent, la lecture mémoire, les 3 modes, la fonction de récompense de la remontée, et pourquoi le bot n'utilise pas un PPO entraîné hors-ligne.

## 1. Arborescence

```
bot-ssbu/
├── INSTALLER.bat              installe tout (Python, ViGEmBus, plugin)
├── LANCER_LE_BOT.bat          ouvre l'interface
├── DIAGNOSTIC.bat             affiche ce que le plugin lit en RAM
├── pyproject.toml / uv.lock   dépendances : pymem, vgamepad, customtkinter
├── bot/
│   ├── __main__.py            ligne de commande (fenêtre, console, diagnostic)
│   ├── gui.py                 interface CustomTkinter + overlay en jeu
│   ├── hotkeys.py             raccourcis clavier globaux (Win32 RegisterHotKey)
│   ├── runner.py              boucle 60 FPS : RAM -> cerveau -> manette, modes, DDA, bilans
│   ├── settings.py            réglages sauvegardés (%APPDATA%\BotSSBU)
│   ├── checks.py              vérifications d'installation + réparations
│   ├── paths.py               chemins (mode script et mode .exe)
│   │
│   ├── ryujinx.py             lecture RAM de Ryujinx (pymem + VirtualQueryEx)
│   ├── telemetry.py           format binaire du paquet 'SSBUAI_V' (miroir du plugin)
│   ├── constants.py           status_kind officiels de SSBU (vérifiés dans skyline-smash)
│   ├── characters.py          les 89 combattants : nom, qualité de remontée
│   ├── stage.py               apprend la map en direct (bords, sol, plateformes)
│   │
│   ├── brain.py               le cerveau : défense, punitions, remontée, rebord, neutre
│   ├── actions.py             enchaînements de touches frame par frame
│   ├── difficulty.py          niveaux, God Mode, Human-Like, interpolation continue
│   ├── dda.py                 Dynamic Difficulty Adjustment (PID)
│   ├── learner.py             apprentissage en direct (bandit contextuel)
│   ├── rewards.py             fonctions de récompense (échanges, remontée)
│   ├── profiler.py            habitudes de l'adversaire
│   ├── stats.py               statistiques et bilan de fin de match
│   └── gamepad.py             manette virtuelle Xbox 360 (ViGEmBus)
├── plugin/
│   ├── src/lib.rs             plugin Skyline (Rust no_std) qui exporte l'état du jeu
│   ├── prebuilt/              plugin compilé + runtime Skyline, prêts à copier
│   └── install_plugin.ps1     copie dans Ryujinx (+ recompilation avec -Rebuild)
├── scripts/                   installateur, build .exe
├── tests/                     tests pytest (cerveau, apprentissage, DDA, format binaire...)
└── .github/workflows/         tests automatiques + Release .exe sur tag
```

## 2. Comment les briques communiquent

```mermaid
flowchart LR
    subgraph Ryujinx["Ryujinx (émulateur)"]
        SSBU["Smash Ultimate"] -- "hooks Skyline\n(1 fois par frame et par perso)" --> PLUG["plugin libssbu_ai_telemetry\nécrit le paquet 'SSBUAI_V'"]
    end
    PLUG -- "RAM invitée" --> READER["ryujinx.py\npymem : ReadProcessMemory\n1 lecture / frame"]
    READER -- "GameState\n(positions, %, hitboxes,\nstatus, bouclier, sauts...)" --> BRAIN["brain.py\ncerveau"]
    DIFF["difficulty.py / dda.py\nréaction, erreurs, niveau"] --> BRAIN
    LEARN["learner.py\nQ(situation, option)"] <--> BRAIN
    BRAIN -- "Pad (sticks + boutons)" --> PAD["gamepad.py\nvgamepad -> ViGEmBus"]
    PAD -- "XInput Controller" --> Ryujinx
    BRAIN --> STATS["stats.py\nbilan + conseils"]
    GUI["gui.py + overlay\n+ raccourcis"] <--> RUNNER["runner.py"]
    RUNNER --- READER & BRAIN & PAD
```

À chaque frame (16,7 ms), le jeu appelle les fonctions accrochées par le plugin. Le plugin recopie l'état des deux combattants dans un paquet en mémoire, puis incrémente `frame_count`. Ensuite :

1. `ryujinx.py` surveille `frame_count`. Dès qu'il change, il relit le paquet entier en un seul `ReadProcessMemory`.
2. `brain.py` décide quoi faire en moins d'une milliseconde.
3. `gamepad.py` envoie l'état de la manette. Ryujinx le lit à la frame suivante.

Il n'y a aucune lecture d'écran : toutes les données sont exactes et déterministes, y compris celles qu'on ne voit pas à l'écran (shield HP, invincibilité, hitboxes).

## 3. Lecture mémoire (`bot/ryujinx.py`)

- On s'attache au processus `Ryujinx.exe` avec pymem.
- On parcourt ses pages mémoire avec `VirtualQueryEx`, en ne gardant que les pages commises et en lecture/écriture.
- On cherche la signature `SSBUAI_V`, puis on valide l'en-tête (version, nombre de joueurs). Le plugin assemble la signature au démarrage, ce qui évite de tomber sur une copie parasite.
- Une fois l'adresse trouvée, une lecture coûte environ 20 µs. Si le jeu redémarre, la signature disparaît et le bot relance la recherche tout seul.

Ce que le plugin exporte pour chaque combattant : position, vitesse, orientation, %, shield HP, vies, état (`status_kind`), frame de l'animation et frame de fin, hitstun restant, invincibilité, vulnérabilité « 2-frames » au rebord, sauts restants, et jusqu'à 4 hitboxes actives (dégâts, angle, rayon, segment).

Limites actuelles du plugin :

- Il n'exporte pas la géométrie des maps. `stage.py` apprend donc la map en observant les persos.
- Projectiles (paquet version 3) : seulement si le bot met le bit `0x04` de `commands` (option expérimentale). Le plugin parcourt les articles 0 à 23 de chaque perso et exporte jusqu'à 4 objets par joueur qui ont une hitbox active (la plus grosse : centre, rayon, vitesse, dégâts).
- La hurtbox est approximée par un rectangle.

Recompiler le plugin demande Rust : `plugin\install_plugin.ps1 -Rebuild`.

## 4. Les 3 modes

| Mode | Réaction | Comportement |
|---|---|---|
| **God Mode** | 0 frame (+ 3 frames de prédiction pour compenser la latence d'entrée) | Défense, parade, tech, DI, punitions, 2-frames et remontées réussis à 100 %, toujours le meilleur choix connu. L'apprentissage reste actif pour exploiter tes habitudes. |
| **Human-Like** | 12 à 18 frames, retard tiré au hasard | Bruit sur le stick (erreurs de spacing), combos sous-optimaux (`combo_quality` = 0,55), 60 % de défense, 72 % de techs. |
| **Coaching adaptatif** | Variable | Le DDA règle le niveau en continu, de Débutant (0) à Parfait (1), et l'apprentissage en direct s'adapte à toi. |

S'y ajoutent les **6 niveaux fixes** et les **entraînements ciblés** (remontée, bouclier, punition).

### DDA (`bot/dda.py`)

Avantage du bot, mesuré en vies :

$$A = (V_{bot} - V_{toi}) + \frac{\%_{toi} - \%_{bot}}{100}$$

Un PID vise $A^* = +0{,}25$ : le bot mène légèrement. Une fois par seconde :

$$e = A^* - A,\qquad skill \leftarrow \mathrm{clip}_{[0{,}05;\,1]}\big(skill + K_p e + K_i \textstyle\sum e + K_d \Delta e\big)$$

Ensuite, `difficulty.interpolate(skill)` calcule tous les paramètres par interpolation linéaire entre les niveaux voisins.

## 5. Pourquoi pas un PPO entraîné hors-ligne ?

Un PPO (Stable-Baselines3) a besoin de 10⁷ à 10⁸ frames pour maîtriser un jeu de combat. Dans le vrai Smash, à 60 images/s, 10⁷ frames représentent **46 heures de jeu non-stop**, et chaque partie doit être relancée à la main. L'ancienne version contournait le problème avec un simulateur maison. Mais sa physique et ses codes d'état ne correspondaient pas au jeu, donc la politique apprise ne valait rien dans Smash : c'est la raison pour laquelle le bot « ne remontait pas, ne shieldait pas, ne grabait pas ».

La version actuelle sépare deux choses :

- **L'exécution** (timings, tech, parade, remontée) est programmée et frame-perfect. Elle n'a pas besoin d'être apprise : les données exactes sont dans la RAM.
- **La stratégie** (quelle approche, quel piège au rebord, quelle remontée) est **apprise en direct contre toi** par un bandit contextuel, une forme de RL qui converge en quelques dizaines d'essais.

Pour chaque situation $c$ (« approche », « proche », « remontée », « rebord_bot », « rebord_adv ») et chaque option $o$ :

$$Q(c,o) \leftarrow Q(c,o) + \alpha\,(R - Q(c,o)),\qquad \alpha = 0{,}15$$

$$P(o \mid c) \propto \exp\!\Big(\log \pi_0(o) + \frac{Q(c,o)}{\tau} + \frac{0{,}5}{\sqrt{1+n(c,o)}}\Big)$$

- $\pi_0$ est la préférence de départ du cerveau (selon le style).
- $\tau = 0{,}35$ est la température.
- Le dernier terme pousse le bot à tester les options peu essayées.

Les valeurs sont sauvegardées dans `%APPDATA%\BotSSBU\apprentissage.json`.

## 6. Fonction de récompense de la remontée

Une récompense « +1 si tu remontes » est trop rare pour apprendre vite, et une récompense naïve, par exemple « proche du rebord = bien », peut créer des comportements absurdes : rester en l'air près du bord sans jamais l'attraper. On utilise donc du **reward shaping par potentiel** (Ng, Harada & Russell, 1999), qui **ne change pas la politique optimale** tout en donnant un signal à chaque frame.

Potentiel d'un état $s$, avec $d(s)$ la distance au point de rebord le plus proche, $D = 100$ et $y_{mort} = y_{sol} - 60$ :

$$\Phi(s) = -\frac{d(s)}{D} - 2\cdot\mathbb{1}[\,y(s) < y_{mort}\,]$$

Récompense à chaque frame :

$$r_t = \gamma\,\Phi(s_{t+1}) - \Phi(s_t) + R_{fin},\qquad \gamma = 0{,}99$$

$$R_{fin} = \begin{cases} +1 & \text{le bot attrape le rebord ou pose le pied sur la scène}\\ -3 & \text{le bot perd une vie} \\ 0 & \text{sinon}\end{cases}$$

- **Se rapprocher du rebord** fait monter $\Phi$, donc $r_t > 0$.
- **Tomber sous la limite de mort** coûte $-2$ d'un coup : le bot apprend à utiliser ses ressources (double saut, haut+B) avant d'être trop bas.
- **Le terme $\gamma$** pénalise légèrement le temps passé hors de la scène : remonter vite vaut mieux.
- **Pourquoi la politique optimale ne change pas** : les termes de potentiel se télescopent sur un épisode, $\sum_t \gamma^t(\gamma\Phi_{t+1}-\Phi_t) = \gamma^T\Phi_T - \Phi_0$. Ce total ne dépend que du point de départ et du point d'arrivée, donc le bot ne peut pas « tricher » en tournant autour du rebord.

Le bot cumule cette récompense pour chacun des plans de remontée possibles :

- **« rebord »** : viser le rebord ;
- **« haut »** : passer au-dessus de l'adversaire qui garde le bord ;
- **« bas »** : haut+B le plus tard possible.

Il apprend ainsi lequel marche contre ta garde de rebord. Code : `bot/rewards.py`.

Pour les échanges en neutre, la récompense est :

$$r = \frac{\Delta\%_{toi} - \Delta\%_{bot}}{10} + 3\cdot\mathbb{1}[\text{vie prise}] - 3\cdot\mathbb{1}[\text{vie perdue}]$$

Elle est mesurée sur les 2 secondes qui suivent chaque décision.
