# Bot SSBU pour Ryujinx

Un bot contre lequel tu peux jouer à **Super Smash Bros. Ultimate** sur l'émulateur **Ryujinx**,
avec **6 niveaux de difficulté**, de "Débutant" à **"Parfait"**.

Le bot lit l'état exact du combat dans la RAM du jeu : positions, dégâts, hitboxes et animations.
Il joue ensuite avec une manette virtuelle, exactement comme un deuxième joueur.

## Les niveaux

| Niveau | Réaction | Ce qu'il fait |
|---|---|---|
| 1 - Débutant | ~0,6 s | Se protège rarement, fait souvent n'importe quoi, ne tech presque jamais |
| 2 - Facile | ~0,45 s | Punit parfois, remontées correctes |
| 3 - Moyen | ~0,3 s | Bouclier et tech une fois sur deux, punit les grosses erreurs |
| 4 - Difficile | ~0,2 s | Bonne DI, garde le rebord, retient tes habitudes |
| 5 - Expert | ~0,12 s | Presque tout réussi, punit hors bouclier |
| 6 - **Parfait** | **0 frame** | Réagit dès la frame où ton attaque apparaît en RAM, **aucune erreur** d'exécution : bouclier ou parade parfaite, tech, DI, punitions, remontées et 2-frames réussis à 100 % |

Tu peux changer de niveau **en plein combat** dans la fenêtre du bot.

> "Parfait", ça veut dire zéro erreur d'exécution et zéro temps de réaction. Il ne connaît
> pourtant que les stratégies programmées dans `bot/brain.py`. Les projectiles, par exemple,
> ne sont pas encore lus par le plugin, donc il ne les voit pas. Ce n'est pas un dieu, mais il ne rate rien de ce qu'il sait faire.

## Ce qu'il faut

- Windows 10 ou 11
- Ryujinx avec Super Smash Bros. Ultimate **v13.0.x** (ton propre dump du jeu)
- Une connexion internet pour la première installation

## Installation (une seule fois)

1. Télécharge le projet (bouton vert **Code → Download ZIP** sur GitHub, ou `git clone`) et décompresse-le.
2. Double-clique sur **`INSTALLER.bat`**. Il installe :
   - Python et les 2 petites bibliothèques du bot (`pymem`, `vgamepad`) dans un dossier `.venv` ;
   - le pilote de manette virtuelle **ViGEmBus** (accepte la fenêtre administrateur) ;
   - **Skyline** et le plugin du bot dans le dossier de Ryujinx.
3. Si c'était la première installation de ViGEmBus, **redémarre le PC**.

Ryujinx en mode *portable* ? Lance-le avant l'installateur : le script trouvera le dossier `portable` tout seul.

## Jouer contre le bot

1. Lance **`LANCER_LE_BOT.bat`**. La fenêtre doit afficher *"Manette virtuelle active"*.
   Lance toujours le bot **avant** de configurer les manettes, sinon Ryujinx ne voit pas la manette virtuelle.
2. Dans Ryujinx :
   - clic droit sur Smash → **Gérer les mods** → vérifie que **skyline** est coché ;
   - **Options → Paramètres → Entrées** :
     - **Joueur 1** : ta manette ou ton clavier ;
     - **Joueur 2** : `XInput Controller`, type **Pro Controller**. Clique sur *Charger* si les touches sont vides, puis *Sauvegarder*.
3. Lance Smash et va en **Combat**. Au choix des persos, mets la case du joueur 2 sur **Joueur** (pas ORD/CPU).
   Avec les boutons *Rejoindre (L+R)*, flèches et *A* de la fenêtre du bot, tu peux choisir le perso du bot.
4. Clique sur **▶ Démarrer** puis lance le combat. Le bot trouve le plugin tout seul au début du combat, en quelques secondes.
5. Tu peux laisser le bot allumé entre les combats. Si tu veux naviguer dans les menus, clique sur **■ Arrêter**.

Garde Ryujinx à **60 FPS** (VSync activée) : le bot vit au rythme des frames du jeu.

## Dépannage

| Problème | Solution |
|---|---|
| "Manette virtuelle indisponible" | Relance `INSTALLER.bat`, puis redémarre le PC. |
| "Plugin introuvable" | Le mod **skyline** doit être coché, le jeu en v13.0.x, et un **combat** doit être en cours. Lance `DIAGNOSTIC.bat` pour voir ce que le bot lit. |
| Le bot ne bouge pas | Le joueur 2 doit être réglé sur "Joueur" (pas ORD), et `XInput Controller` assigné au joueur 2 dans Ryujinx. |
| Attaque et spécial inversés | Dans la fenêtre du bot, passe *Boutons* de `nintendo` à `xbox`. |
| Le bot joue le mauvais perso (toi !) | Mets *Le bot joue en* sur le bon numéro de joueur. |
| Erreur de permission | Si Ryujinx tourne en administrateur, lance aussi le bot en administrateur. |

## Pour les curieux / développeurs

```
bot/
  brain.py       le cerveau : défense, punitions, remontée, rebord, neutre
  difficulty.py  les 6 niveaux (tous les réglages sont là)
  actions.py     les enchaînements de touches (saut court + aérien, chope, smash...)
  stage.py       apprend la taille du terrain pendant le combat
  profiler.py    retient tes habitudes (bouclier, options au rebord)
  telemetry.py   format des données envoyées par le plugin
  ryujinx.py     lecture de la RAM de Ryujinx
  gamepad.py     manette virtuelle
  runner.py      boucle temps réel
  gui.py         la fenêtre
plugin/          plugin Skyline (Rust) qui exporte l'état du jeu + binaires prêts à l'emploi
tests/           tests automatiques (pytest)
```

Lancer sans fenêtre : `.venv\Scripts\python -m bot --console -d parfait -j 2`

Lancer les tests : `uv run --with pytest pytest`

Recompiler le plugin (Rust requis) : `powershell -File plugin\install_plugin.ps1 -Rebuild`

Ce projet ne contient aucun fichier de Nintendo. Utilise-le uniquement avec ta propre copie du jeu.
