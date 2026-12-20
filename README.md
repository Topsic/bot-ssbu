# Bot SSBU pour Ryujinx

Un bot contre lequel tu peux jouer à **Super Smash Bros. Ultimate** sur l'émulateur **Ryujinx**.

Le bot lit l'état exact du combat dans la RAM du jeu : positions, dégâts, hitboxes, bouclier, invincibilité et animations. Il joue ensuite avec une manette virtuelle, exactement comme un deuxième joueur. Il n'y a aucune lecture d'écran, donc aucun retard.

## Ce qu'il sait faire

- **3 modes + 6 niveaux** :
  - **God Mode** : réaction en 0 frame et aucune erreur. Bouclier, parade parfaite, tech, DI, punitions hors bouclier, 2-frames au rebord et remontées réussis à 100 %.
  - **Human-Like** : réagit comme un bon joueur (12 à 18 frames), avec des erreurs de spacing et des combos pas toujours optimaux.
  - **Coaching adaptatif** : il ajuste son niveau en continu pour rester *juste un peu* meilleur que toi, et **apprend ce qui marche contre toi** pendant que tu joues. Il retient tout d'une session à l'autre.
  - **6 niveaux fixes**, de Débutant à Parfait.
- **Entraînements ciblés** : remontée (il t'éjecte et garde le rebord), bouclier et parade (il attaque sans arrêt), punition (il fait exprès des attaques risquées).
- **5 styles** : Équilibré, Agressif, Défensif, Piégeur, et **Fou** (dash dance, RAR, double nair, up smash annulé par saut, dair en fast fall, nargue).
- **Apprend toutes les attaques en les voyant** : pour chaque perso, à quelle frame chaque coup sort et jusqu'où il porte (devant, derrière, en haut, en bas). La fois suivante, il esquive ou met son bouclier dès la 1re frame. Fichier `%APPDATA%\BotSSBU\attaques.json`.
- **Progresse à chaque match** : tout ce qu'il apprend (ses choix, les attaques, tes habitudes au rebord et en défense, l'historique des matchs) est stocké dans une base de données SQLite, `%APPDATA%\BotSSBU\bot.db`. L'onglet Bilan montre sa progression. Pour repartir de zéro, supprime ce fichier.
- **Furie anti t-bag** : si tu t'accroupis 3 fois de suite près de lui, il passe instantanément en niveau parfait et intouchable, jusqu'à ce qu'il t'ait pris une vie. Désactivable (« Furie si tu le t-bag »).
- **Le cerveau du bot** : dans l'onglet Bilan, le bouton « Voir le cerveau du bot » ouvre une page qui montre tout ce qu'il a appris : les persos qu'il connaît, sa progression contre toi, pour chaque perso ses attaques (démarrage, portée, dégâts) et les choix qui marchent ou pas, tes habitudes et l'historique des matchs.
- **Aucun plafond** : il apprend dans tous les modes, et pour chaque perso adverse séparément (en partant de son expérience générale). Défense, hors-bouclier, projections, punitions, approche, remontée, pièges au rebord : tout s'ajuste à toi. Plus il a joué, plus il exploite ce qui marche ; s'il perd plusieurs matchs d'affilée, il cherche d'autres stratégies au lieu de s'entêter.
- **Remontée calculée, plus de morts bêtes** : le bot mesure la physique de son perso en jouant (gravité, vitesse de chute, vitesse en l'air, double saut, distance réelle de son haut+B) et la garde d'un match à l'autre. Hors de la scène, il simule frame par frame toutes les façons de revenir et garde son double saut et son haut+B jusqu'au dernier moment sûr. Il ne lance plus un aérien ou un lâcher de rebord s'il ne peut pas revenir après, et il abandonne un aérien commencé s'il n'a plus le temps de rentrer. DI de survie perpendiculaire à l'éjection.
- **Vrais combos** : quand tu es touché, il compte les frames de hitstun qui te restent et ne choisit que des suites qui sortent AVANT que tu puisses agir (coups au sol, aériens en saut court ou complet, attaque en course), là où tu seras vraiment (ton éjection ralentit à chaque frame). À % de kill, il prend le coup qui tue. Si aucune suite ne touche, il se place sous ta trajectoire au lieu de frapper dans le vide.
- **Punition garantie** : quand tu rates un coup, il ne punit qu'avec ce qui arrive avant la fin de ton lag (course comprise). Sinon il reste à sa place au lieu de courir dans ton bouclier.
- **Espacement au neutre** : il calcule ta zone de menace (tes coups rapides au sol, épée comprise, et ton attaque en course s'il ne peut pas y réagir à temps). Il se tient juste à l'extérieur : il t'attend, te provoque (dash dance) ou avance, et apprend ce qui marche contre toi. Si tu fonces, il lance le coup qui te cueille à l'arrivée. Si tu sautes vers lui, il te frappe en l'air ou recule hors de ton aérien. Dans ta portée sans pouvoir frapper le premier, il en sort au lieu d'avancer.
- **Garde du rebord calculée** : il mesure aussi la physique de TON perso (gravité, sauts, haut+B) et simule ta remontée. Si tu ne peux plus revenir, il te laisse tomber sans prendre de risque. Si tu reviens par le haut, il t'attend là où tu vas te poser. Sinon, 2-frame, piège au rebord, coup au sol qui t'attrape dans ta chute, ou aérien hors de la scène seulement s'il touche et que le bot peut revenir.
- **Recule hors de tes coups** : face à une attaque qu'il a déjà vue, s'il a le temps de sortir de sa portée, il recule au lieu de mettre son bouclier, puis te punit dans le vide.
- **Voit les projectiles (expérimental)** : avec l'option « Voit les projectiles » (onglet des réglages), le plugin lit chaque objet lancé qui a une hitbox (boule de feu, flèche, bombe...) : position, vitesse, taille, dégâts. Le bot calcule quand il va le toucher, puis met son bouclier (parade parfaite en niveau parfait) ou saute ceux qui arrivent au ras du sol. Il apprend quelle défense marche le mieux. L'option est désactivée par défaut : si Smash plante avec, décoche-la, tout le reste marche pareil. Il faut le nouveau plugin (Vérifications → Réparer).
- **2-frame anticipé** : il calcule quand tu vas attraper le rebord et lance son smash bas pour qu'il touche pile dans la fenêtre de 2 frames.
- **Nouvelle partie automatique, perso au hasard ou perso choisi** : dans les menus, le bot regarde l'écran de Ryujinx. Apprends-lui les menus une fois dans l'onglet **Menus** : va sur chaque écran dans le jeu (résultats, sélection des persos) et clique sur le bouton correspondant, puis marque le curseur du bot et la case « ? » (et les persos que tu veux) sur une capture. Par défaut il prend le perso aléatoire.
- **Prédit ce qui va le toucher** : pour chaque coup déjà vu, il sait dès la 1re frame s'il va l'atteindre (portée, position, s'il court dedans). Si le coup ne l'atteint pas, il ne se défend pas pour rien et le punit.
- **Ses coups touchent** : avant de lancer une attaque, il calcule où tu seras quand elle sortira (un smash met ~15 frames, un jab 3) et vérifie que tu seras dans sa portée réelle, mesurée sur son perso. Sinon il ne frappe pas dans le vide : il se place au bout de sa portée d'abord. Chaque coup est ensuite noté « touché » ou « raté » contre ton perso, et il utilise de plus en plus ceux qui touchent.
- **Mémoire des matchs** : chaque match est enregistré en détail dans la base (`bot.db`) : chaque vie perdue (par qui, à quel %, où, comment et par quel coup), chaque remontée du bot (plan, outils, réussie ou non), chaque coup lancé (touché ou raté, vies prises) et chaque choix appris. Au début d'un match, le bot relit ce qu'il sait du matchup : tes habitudes contre ce perso, les coups qui t'ont tué (préférés quand tu es à % de kill), et s'il rate souvent ses remontées avec son perso (il devient alors plus prudent hors de la scène). La page « cerveau » montre pourquoi il perd ses vies.
- **Steve** : le plugin lit ses ressources (bois, pierre, fer, or, redstone, diamant, terre) et la position exacte de ses blocs posés, les tiens comme les siens, même quand personne n'est dessus. Le bot sait quand un bloc recouvre un rebord, saute par-dessus un mur de blocs, et ne dérègle plus sa carte de la map à cause d'eux. Quand il joue Steve, il remonte en posant un bloc sous lui, recouvre le rebord quand tu es hors de la scène, mine seulement s'il manque de fer ou de quoi faire des blocs, et lance le wagonnet s'il a du fer. Avec un ancien plugin, tout marche sauf la lecture des ressources et des blocs (Vérifications → Réparer).
- **Ice Climbers** : le bot suit Popo (celui qu'on contrôle) et pas Nana, et il voit aussi les coups de Nana quand c'est toi qui les joues. Il ne fait pas encore de « désynchro » (Nana qui fait autre chose que Popo).
- **Intouchable** : les coups et les chopes traversent le bot (option du plugin, `Ctrl+Maj+I`).
- **Reconnaît tous les états du jeu** : invincibilité (il attend qu'elle finisse au lieu de frapper dans le vide), étourdi, enterré, gelé, endormi, avalé, tenu (il martèle pour se libérer, ou te met un smash chargé si c'est toi).
- **Il connaît les 89 combattants**, avec la qualité de remontée de chacun, et **s'adapte à n'importe quelle map** : il apprend les bords, le sol et les plateformes en quelques secondes.
- **Il chambre** : t-bag et nargue quand il te prend une vie (désactivable).
- **Bilan de fin de match** : dégâts, techs ratés, roulades, et tes habitudes repérées, avec des **conseils pour progresser**.
- **Confort** :
  - **overlay** par-dessus le jeu, qui montre le niveau, l'action du bot et les dégâts ;
  - **raccourcis clavier en jeu** pour changer de niveau sans quitter Smash ;
  - **détection automatique** du joueur que contrôle le bot ;
  - onglet **Vérifications**, avec un bouton *Réparer* sur chaque problème.

> **God Mode, ça veut dire zéro erreur d'exécution et zéro temps de réaction.**
> Il ne connaît que les stratégies programmées dans `bot/brain.py`. Ce n'est pas un dieu, mais il ne rate
> rien de ce qu'il sait faire.

## Le plus simple : la version .exe

Va dans **Releases** (colonne de droite sur GitHub), télécharge `BotSSBU-windows.zip` et décompresse-le. Lance ensuite **`BotSSBU.exe`** : pas besoin d'installer Python.

Dans l'onglet **Vérifications**, clique sur *Réparer* pour chaque ligne rouge. Les boutons installent ViGEmBus et le plugin. Passe ensuite directement à **« Jouer contre le bot »** plus bas.

Si tu préfères installer depuis le code source, suis l'installation pas à pas ci-dessous.

## Ce qu'il faut avant de commencer

- **Windows 10 ou 11**
- **Ryujinx** déjà installé, qui lance Smash correctement (tu dois pouvoir faire un combat normal)
- **Super Smash Bros. Ultimate en version 13.0.x**, ta propre copie. Pour vérifier : dans Ryujinx, la
  colonne *Version* de la liste des jeux doit afficher `13.0.x`. Sinon, installe la mise à jour 13.0.x
  (clic droit sur le jeu → *Gérer les mises à jour*).
- Une **connexion internet** pour la première installation (environ 50 Mo à télécharger)

Pas besoin d'installer Python toi-même : l'installateur s'en charge.

## Installation pas à pas (une seule fois)

### Étape 1 : récupérer le projet

- **Sans git** : sur la page GitHub du projet, bouton vert **Code** → **Download ZIP**.
  Fais ensuite clic droit sur le ZIP → **Extraire tout...** et mets le dossier où tu veux, par exemple `Documents\bot-ssbu`.
- **Avec git** :
  ```powershell
  git clone <adresse-du-depot> bot-ssbu
  ```

> Ne lance rien depuis l'intérieur du ZIP : extrais-le d'abord.

### Étape 2 : lancer l'installateur

1. **Ferme Ryujinx** s'il est ouvert, sauf si tu utilises Ryujinx en mode *portable*. Dans ce cas, laisse-le ouvert pour que l'installateur trouve son dossier.
2. Double-clique sur **`INSTALLER.bat`**.
   - Si Windows affiche *"Windows a protégé votre ordinateur"*, clique sur **Informations complémentaires**, puis sur **Exécuter quand même**.
3. Laisse-le travailler. Il fait 3 choses, et tu verras les étapes défiler :

   | Étape affichée | Ce qu'elle fait |
   |---|---|
   | `Python et dependances` | Télécharge Python et les 2 petites bibliothèques du bot dans un dossier `.venv` |
   | `Pilote de manette virtuelle (ViGEmBus)` | Installe le pilote qui crée la manette du bot. **Une fenêtre administrateur s'ouvre : clique sur Oui**, puis accepte l'installation |
   | `Plugin Skyline dans Ryujinx` | Copie Skyline et le plugin du bot dans le dossier des mods de Ryujinx |

4. À la fin, tu dois lire **`Installation terminee`** en vert.
   En cas de problème, une ligne rouge **`ERREUR D'INSTALLATION : ...`** s'affiche : regarde le tableau *Problèmes d'installation* plus bas.

### Étape 3 : redémarrer le PC

Si c'est la première fois que ViGEmBus est installé, **redémarre le PC**, sinon la manette virtuelle n'apparaîtra pas.

### Étape 4 : vérifier que tout est bon

1. Double-clique sur **`LANCER_LE_BOT.bat`**. La fenêtre du bot s'ouvre.
2. En bas, la ligne *Manette* doit afficher **`Manette virtuelle active (XInput Controller)`**.
3. Ouvre Ryujinx, fais clic droit sur Smash → **Gérer les mods** : **skyline** doit apparaître et être **coché**.

Si les 3 points sont bons, l'installation est finie. Passe à *Jouer contre le bot*.

### Problèmes d'installation

| Message | Solution |
|---|---|
| `uv introuvable apres installation` | Redémarre le PC puis relance `INSTALLER.bat`. |
| `uv sync a echoue` | Vérifie ta connexion internet, désactive un éventuel VPN ou proxy, puis relance. |
| `winget absent` | Installe ViGEmBus à la main : [page des versions de ViGEmBus](https://github.com/nefarius/ViGEmBus/releases), fichier `ViGEmBus_..._x64_x86_arm64.exe`. Redémarre ensuite le PC. |
| La fenêtre administrateur a été refusée | Relance `INSTALLER.bat` et clique sur **Oui** cette fois. |
| "Manette virtuelle indisponible" au lancement | ViGEmBus n'est pas actif : redémarre le PC. Si ça persiste, installe-le à la main (voir la ligne `winget absent`). |
| skyline n'apparaît pas dans *Gérer les mods* | Ryujinx utilise sûrement un autre dossier, par exemple en mode portable. Ouvre PowerShell dans le dossier du bot et indique le bon dossier : `powershell -ExecutionPolicy Bypass -File plugin\install_plugin.ps1 -RyujinxDataDir "C:\chemin\vers\Ryujinx\portable"` |
| La fenêtre de l'installateur se ferme tout de suite | Fais clic droit sur `INSTALLER.bat` → **Exécuter en tant qu'administrateur**. |

## Jouer contre le bot

1. Lance **`LANCER_LE_BOT.bat`**, ou `BotSSBU.exe`. Lance toujours le bot **avant** de configurer les manettes, sinon Ryujinx ne voit pas la manette virtuelle.
2. Onglet **Vérifications** : tout doit être vert.
3. Dans Ryujinx, une seule fois :
   - clic droit sur Smash → **Gérer les mods** → vérifie que **skyline** est coché ;
   - **Options → Paramètres → Entrées** :
     - **Joueur 1** : ta manette ou ton clavier ;
     - **Joueur 2** : **`XInput Controller`** (parfois suivi de « (0) ») (c'est la manette du bot ; elle n'apparaît que quand la fenêtre du bot est ouverte), type **Pro Controller**. Clique sur *Charger* si les touches sont vides, puis *Sauvegarder*.
4. Lance Smash et va en **Combat**. Au choix des persos, mets la case du joueur 2 sur **Joueur** (pas ORD/CPU). Les boutons *Rejoindre (L+R)*, les flèches et *A* de l'onglet Vérifications te servent à choisir le perso du bot.
5. Onglet **Jouer** : choisis le mode, puis clique sur **▶ DÉMARRER** et lance le combat. Au début du combat, le bot trouve le plugin et vérifie tout seul quel joueur il contrôle : il bouge un peu à gauche et à droite.
6. À la fin du match, l'onglet **Bilan** affiche tes stats et des conseils. Tous les bilans sont aussi enregistrés dans `%APPDATA%\BotSSBU\bilans`.

Garde Ryujinx à **60 FPS** (VSync activée) : le bot vit au rythme des frames du jeu.

### Raccourcis clavier (marchent même quand Smash est au premier plan)

| Raccourci | Effet |
|---|---|
| `Ctrl+Maj+1` … `Ctrl+Maj+6` | Niveau Débutant … Parfait |
| `Ctrl+Maj+G` | God Mode |
| `Ctrl+Maj+H` | Human-Like |
| `Ctrl+Maj+A` | Coaching adaptatif |
| `Ctrl+Maj+P` | Pause / reprise du bot |
| `Ctrl+Maj+O` | Afficher / cacher la barre de contrôle par-dessus le jeu |
| `Ctrl+Maj+S` | Démarrer / arrêter le bot |
| `Ctrl+Maj+I` | Intouchable oui / non |

La barre (overlay) a ses propres boutons : ▶/■ démarrer-arrêter, changer de mode, Intouchable. Elle se déplace à la souris.

> Ferme **Ryujinx avant** le bot : fermer le bot débranche sa manette virtuelle, ce qui peut faire planter Ryujinx 1.4.

## Dépannage

| Problème | Solution |
|---|---|
| "Manette virtuelle indisponible" | Relance `INSTALLER.bat`, puis redémarre le PC. |
| "Plugin introuvable" | Le mod **skyline** doit être coché, le jeu en v13.0.x, et un **combat** doit être en cours. Lance `DIAGNOSTIC.bat` pour voir ce que le bot lit. |
| Je ne trouve pas la manette du bot dans Ryujinx | Elle n'existe **que quand la fenêtre du bot est ouverte**. Ouvre d'abord le bot, puis dans Ryujinx ferme et rouvre *Paramètres → Entrées*. Dans la liste du Joueur 2, choisis **XInput Controller** (parfois suivi d'un numéro). Si tu as aussi une vraie manette Xbox, il y en aura deux : celle du bot est celle qui disparaît quand tu fermes le bot. Si la fenêtre du bot affiche « Manette virtuelle indisponible », redémarre le PC. |
| Le bot ne bouge pas | Le joueur 2 doit être réglé sur "Joueur" (pas ORD), et `XInput Controller` assigné au joueur 2 dans Ryujinx. |
| Attaque et spécial inversés | Dans la fenêtre du bot, passe *Boutons* de `nintendo` à `xbox`. |
| Le bot joue le mauvais perso (toi !) | Laisse *Le bot joue en* sur « Détection automatique », ou choisis le bon numéro. |
| Le bot ne remonte pas / ne bouge pas quand il est éjecté | Presque toujours : la manette du bot n'est pas assignée au Joueur 2 dans Ryujinx (la fenêtre du bot affiche alors ⚠ en haut de l'onglet Jouer). Si tout est vert et qu'il ne remonte quand même pas, envoie `%APPDATA%\BotSSBU\trace.csv` : c'est la « boîte noire » des 2 dernières minutes (ce que le bot voit et appuie à chaque frame). |
| Une erreur s'affiche / le bot plante | Les détails sont notés dans `%APPDATA%\BotSSBU\erreurs.log`. Envoie ce fichier (ou une capture d'écran) pour qu'on corrige. |
| Je veux remettre l'apprentissage à zéro | Supprime `%APPDATA%\BotSSBU\apprentissage.json`. |
| Erreur de permission | Si Ryujinx tourne en administrateur, lance aussi le bot en administrateur. |

## Pour les curieux / développeurs

Toute l'architecture est expliquée dans **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** :
- le diagramme qui montre comment communiquent le lecteur RAM, le cerveau et la manette ;
- la lecture mémoire ;
- les 3 modes et le DDA ;
- l'apprentissage en direct ;
- les maths de la fonction de récompense de la remontée.

Commandes utiles :

- Lancer sans fenêtre : `.venv\Scripts\python -m bot --console -m god`
- Lancer les tests : `uv run --with pytest pytest`
- Construire le .exe : `powershell -File scripts\build_exe.ps1`
- Publier une Release : pousse un tag `v*` (exemple : `git tag v2.1.0 && git push --tags`). GitHub construit le .exe et le met dans les Releases.
- Recompiler le plugin (Rust requis) : `powershell -File plugin\install_plugin.ps1 -Rebuild`

Ce projet ne contient aucun fichier de Nintendo. Utilise-le uniquement avec ta propre copie du jeu.
