# Ingénieur de course (iRacing)

Application Windows qui remplace CrewChief pour l'utilisateur : spotter, ingénieur de course, commandes vocales. Projet original : ne pas reprendre le code, les sons ni le nom de CrewChief. Langue des échanges : français.

## Décisions (2026-12-26)

- **iRacing seulement** pour commencer (télémétrie par mémoire partagée `Local\IRSDKMemMapFileName`). D'autres simulateurs plus tard, peut-être.
- **Bilingue** : voix et commandes en français et en anglais (`--lang fr|en`). Chaque phrase a ses deux versions dans `voice.PHRASES` (un test le vérifie).
- **Ingénieur à deux niveaux** : commandes vocales fixes, hors ligne, pour l'urgent (essence, écarts); IA conversationnelle (Claude) pour les questions ouvertes (stratégie, analyse), plus tard.
- **Python 3.12, bibliothèque standard autant que possible** (mmap, struct, ctypes, winsound). Une dépendance doit être justifiée. Seules dépendances : vosk et sounddevice (reconnaissance vocale; Python standard ne lit pas le micro), facultatives : sans elles, pas de commandes vocales.
- L'utilisateur préfère avancer par petits incréments, un point à la fois, avec peu de questions. Après chaque incrément : tests, puis commit et push sur https://github.com/seblacasse1986/IngenieurCourse.

## Architecture

- `ingenieur/irsdk.py` : lecture du format irsdk (en-tête, variables, tampons), commun à la mémoire partagée (`LiveSdk`, attend l'événement `Local\IRSDKDataValidEvent`, prend le tampon au `tickCount` le plus récent) et aux fichiers `.ibt` (`IbtFile`, sous-en-tête disque à l'octet 112).
- `ingenieur/spotter.py` : logique pure sur `CarLeftRight` (0 off, 1 dégagé, 2 gauche, 3 droite, 4 des deux côtés, 5 deux à gauche, 6 deux à droite). Un état doit tenir 50 ms (anti-scintillement), rappel « toujours là » aux 4 s, muet si aux puits, hors piste ou < 8 m/s.
- `ingenieur/engineer.py` : essence. Moyenne des 3 derniers tours valides (pas au stand, pas de ravitaillement, > 0,1 L, à ±50 % de la moyenne : les séances d'essais ont des resets qui remontent l'essence).
- `ingenieur/voice.py` : rendu SAPI (PowerShell `System.Speech`, en lot) vers un cache WAV dans `%LOCALAPPDATA%\IngenieurCourse\voice` (nom = hash de culture, vitesse, texte); lecture `winsound`. `say_now` (spotter, `SND_ASYNC`, coupe le reste), `say` (file d'attente, `SND_NOSTOP`, message périmé après 10 s).
- `ingenieur/piper.py` : voix française hors ligne Piper (moteur 2023.11.14-2 + `fr_FR-tom-medium`), téléchargée au premier lancement dans `%LOCALAPPDATA%\IngenieurCourse\piper`. Rendu en lot (`--json-input`), vitesse par `--length_scale`, volume appliqué au WAV. `fr_FR-siwis-medium` est incompatible avec ce piper.exe. Sans Piper : SAPI, et l'anglais si aucune voix fr-FR.
- `ingenieur/listen.py` : push-to-talk (touche E par défaut, `GetAsyncKeyState`, fonctionne même si iRacing a le focus) et reconnaissance Vosk hors ligne limitée à une grammaire (les phrases de `commands.py` + `[unk]`). Micro : sounddevice 16 kHz mono. Modèles `vosk-model-small-fr-0.22` / `vosk-model-small-en-us-0.15` dans `%LOCALAPPDATA%\IngenieurCourse\models`, téléchargés au premier lancement. N'écoute que pendant l'appui : l'utilisateur parle à ses amis avec une autre touche (demandé le 2026-12-26).
- `ingenieur/commands.py` : commandes (fr/en) → réponse (essence, position, dernier/meilleur tour, tours ou temps restants, radio). Réponses lues dans la dernière image de télémétrie.
- `ingenieur/pit.py` : arrêt au stand (demandé le 2026-12-26). Commandes envoyées par `SendNotifyMessageW(HWND_BROADCAST, RegisterWindowMessageW("IRSDK_BROADCASTMSG"), MAKELONG(9 = PitCommand, mode), valeur)`; modes 0 tout effacer, 1 pare-brise, 2 essence (litres à ajouter), 3-6 pneus LF/RF/LR/RR (pression kPa, 0 = garder), 7 sans pneus, 8 réparation rapide, 9-11 effacer pare-brise/réparation/essence, 12 gomme (index de `DriverTires`). État lu dans `PitSvFlags`, `PitSv*P` (kPa), `PitSvFuel`; réservoir et gommes dans le YAML de session (`parse_session`). Les commandes avec nombre (`{n}` psi 1-5, `{l}` litres 5-90 par 5) sont développées en phrases par `commands.phrasebook`. **Envoi pas encore vérifié dans le simulateur** (fermé au moment du test) : le premier essai réel reste à faire.
- `ingenieur/gaps.py` : écarts devant/derrière (classement de la catégorie, `CarIdxClassPosition`). Course : écart = Δtours × temps au tour + Δ`CarIdxEstTime` (juste même si l'un a passé la ligne). Tendance relevée à chaque passage de ma ligne (3 tours max), remise à zéro aux stands. Alertes : devant < 3 s et on reprend ≥ 0,15 s/tour; derrière < 1,5 s et il reprend ≥ 0,15 s/tour; au plus aux 2 tours par côté. Hors course : écart au meilleur tour. Noms, iRating, licence et SR (`LicString` « B 3.41 ») et types de séance tirés du YAML (`parse_session`, découpé par bloc `- CarIdx:`) : « qui est devant / derrière ». **Pas encore vérifié en course réelle** (les .ibt n'ont pas les `CarIdx*`).
- `ingenieur/drivers.py` : position d'un pilote par nom ou numéro (demandé le 2026-12-26). Phrases générées pour les pilotes de la séance (`Race.set_session` → `Listener.set_phrases`, seulement si les pilotes changent). Vosk ignore les mots hors vocabulaire (`Listener.knows`) : noms essayés avec accents puis coupés en deux mots connus; sinon, le numéro. Les noms brouillent un peu les commandes fixes : un deuxième reconnaisseur, limité à celles-ci, sert de repli (`Race.understand`). Homonymes : tous annoncés (3 max). Position dans la catégorie. **Pas encore vérifié en direct.**
- `ingenieur/strategy.py` : stratégie de base (demandée le 2026-12-26). Fenêtre = [fin - n × plein, dernier tour avec l'essence à bord - 0,3 tour]; tour visé : le plus tard - 1 si on garde les pneus, relais égaux si on les change, tour de la pluie + 1 si on l'attend. **Pas de prévisions dans la télémétrie** : le pilote les dit (`rain_in`). Pneus : `*wear*` n'est mis à jour qu'au stand; dégradation = pente des tours propres du relais + allègement en essence. Hypothèses à ajuster : `TIRE_COST` 15 s, `FUEL_WEIGHT`, `MIN_WEAR`, `HOT`/`COLD`. Temps au tour mesurés sur `SessionTime` (`LapLastLapTime` arrive en retard à la ligne). Ne parle qu'à `SessionState` 4. Rejoué sur de vraies courses `.ibt` (Zandvoort 2026-10-04 : fenêtre 7-18, arrêt réel au tour 15); pluie en cours de course et changement de pneus testés seulement par tests unitaires.
- `ingenieur/settings.py` + `ingenieur/gui.py` : réglages JSON dans `%LOCALAPPDATA%\IngenieurCourse\settings.json`, fenêtre tkinter (bibliothèque standard), `parametres.bat`. `__main__` s'en sert comme valeurs par défaut des options.
- `ingenieur/__main__.py` : boucle en direct ou reprise `.ibt` (`--speed`, `--mute`).

## À savoir

- **Ne jamais créer la mémoire partagée d'iRacing** (`mmap.mmap(-1, …, tagname=…)` la crée, en lecture seule, si elle n'existe pas) : lancée avant le simulateur, l'application bloquait la télémétrie d'iRacing pour tous, SimHub compris (constaté le 2026-12-26). `SharedMemory` l'ouvre seulement (`OpenFileMappingW` + `MapViewOfFile`, taille par `VirtualQuery`) et la relâche quand iRacing se ferme. Sur ce poste, le plugin Stream Deck `de.itxware.iracing` et SimHub tournent aussi et lisent la même mémoire.

- **Le compteur `Lap` passe de 0 à 1 sur la grille** : ce faux tour (0,2 L) fixait la moyenne d'essence et faisait rejeter tous les vrais tours (corrigé le 2026-12-26 dans `engineer.py`). Toujours essayer un changement sur une vraie course rejouée, pas seulement sur des images simulées.
- Les `.ibt` (environ 690 dans `Documents\iRacing\telemetry`) n'ont **que la voiture du pilote** : pas de `CarLeftRight`, pas de `CarIdx*`. Le spotter et tout ce qui touche les autres voitures (écarts, positions) se testent en direct ou par tests unitaires.
- Windows n'a que les voix SAPI anglaises (David, Zira) : le français passe par Piper.
- Python : `%LOCALAPPDATA%\Programs\Python\Python312\python.exe` (la commande `python` du poste pointe vers le Microsoft Store).

## Feuille de route

1. ~~Télémétrie (direct + reprise), voix, spotter, essence~~ (fait le 2026-12-26).
2. ~~Voix française~~ (fait le 2026-12-26 : Piper, voix `fr_FR-tom-medium`).
3. Ingénieur : ~~écarts devant/derrière et tendance~~ (fait le 2026-12-26). Ensuite : temps perdu au stand, position à la sortie, undercut (demandé le 2026-12-26), ~~stratégie de base : tour d'arrêt, pneus, pluie~~ (fait le 2026-12-26), puis Claude pour la stratégie. Aussi : drapeaux, fin de course (tours ou temps restants), temps au tour.
4. ~~Commandes vocales : push-to-talk (touche E), reconnaissance hors ligne fr/en, commandes fixes~~ (fait le 2026-12-26). Reste : bouton du volant comme touche, plus de commandes.
5. IA conversationnelle (Claude) pour les questions ouvertes.
6. ~~Réglages et interface simple~~ (fait le 2026-12-26 : `gui.py` tkinter, `settings.py`, `parametres.bat`). Reste : bouton du volant, démarrage avec iRacing.
