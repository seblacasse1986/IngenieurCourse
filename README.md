# Ingénieur de course pour iRacing

Spotter et ingénieur de course à la voix, en français ou en anglais, avec commandes vocales au push-to-talk.

## Ce qui fonctionne

- **Spotter** : voiture à gauche / à droite, trois de front (au milieu, à gauche, à droite), dégagé, « toujours là » si la voiture reste à côté. Se tait aux puits et à basse vitesse.
- **Ingénieur** : consommation moyenne d'essence (3 derniers tours valides) et autonomie en tours, annoncée à la ligne (aux 5 tours, puis à chaque tour sous 5 tours d'essence). Les tours au stand, les ravitaillements, les resets et la voiture arrêtée sont écartés de la moyenne.
- **Écarts** : temps avec le pilote devant et derrière (ta catégorie) et tendance (« tu reprends 3 dixièmes au tour », « il te reprend… »), mesurée à chaque passage de ligne sur les 3 derniers tours. Alerte automatique quand tu rattrapes la voiture devant (moins de 3 s) ou que celle derrière revient (moins de 1,5 s). Hors course : écart au meilleur tour.
- **Stratégie** (en course) : fenêtre d'arrêt selon l'essence, tour conseillé, pneus à changer ou à garder (rythme des tours, usure lue au stand, température de piste), piste qui se mouille ou qui sèche. iRacing ne donne pas les prévisions aux applications : dis « pluie dans vingt minutes » et l'arrêt est recalé sur la pluie. Annonce l'arrêt deux tours avant, puis au tour voulu, avec les litres à mettre (et une alerte si l'essence demandée dans iRacing ne suffit pas), la position à la sortie et le trafic devant et derrière. La prédiction suppose que les autres ne s'arrêtent pas.
- **Force du peloton (SOF)** : annoncée au tour de formation, pour ta catégorie. Calculée à partir des iRating (iRacing ne la donne pas) : elle peut différer un peu du chiffre officiel.
- **Incidents** : à chaque sortie de piste, perte de contrôle ou contact, dit la cause, les x ajoutés et ton total sur la limite de la course; avertit à 4 x ou moins de la disqualification ou d'une pénalité. En équipe, c'est le total de l'équipe.
- **Classement en essais et en qualif** : ta position, celle des autres pilotes et les écarts « au classement » suivent le meilleur tour de chacun dans la séance, par catégorie.
- **Rythme et pilotage** : annonce ton meilleur tour, et si tes temps s'améliorent ou se dégradent (3 derniers tours propres contre les 3 d'avant). Quand ça se dégrade, il dit où. Sur demande, les deux freinages où tu perds le plus et quoi changer : freiner plus tard ou plus tôt, moins fort mais plus longtemps, reprendre les gaz plus tôt, garder plus de vitesse. Il te compare à tes propres meilleurs passages. Le numéro du virage vient en premier (« Virage 5 : freine 10 mètres plus tard »). Après ton passage, il dit si le conseil a été suivi et quoi corriger, trois passages au plus. iRacing ne donne pas la place des virages : les numéros sont déduits de ta trajectoire et peuvent différer des numéros officiels sur certains circuits. `python -m ingenieur.coach` reprend tes records dans tes télémétries.
- **Radar** : petite fenêtre transparente par-dessus le jeu, à cocher dans `parametres.bat` (désactivée au départ; bouton « Placer » pour la glisser où tu veux, et taille au choix). Montre les voitures à moins de 20 m devant et derrière; se cache quand il n'y a personne et aux puits. iRacing ne donne pas la place des voitures en largeur : une voiture devant ou derrière est dessinée au centre, et passe à gauche ou à droite une fois à ta hauteur. iRacing doit être en mode fenêtré ou sans bordure; pas visible en VR.
- **Voix** : en français, Tom (Piper) ou, plus naturelles, Estelle, Javert, Charles et Alba (Pocket TTS), au choix dans `parametres.bat`, avec un effet radio à cocher. Tout est hors ligne; Pocket TTS se télécharge au premier choix (~235 Mo). Le curseur « Vitesse » n'agit que sur Tom et les voix Windows. En cas de panne, l'ingénieur continue avec Tom.
- **Commandes vocales** : tiens la touche **E** (bip), pose ta question, relâche. L'application n'écoute que pendant l'appui : tu peux parler à tes amis avec une autre touche sans la déranger. Reconnaissance hors ligne (Vosk), limitée à la liste de commandes :

  Dans `parametres.bat` : choix du micro, bouton « Tester » (niveau et phrase comprise), et « Garder les phrases non comprises » (désactivé au départ; enregistrées sur ton PC seulement, 200 au plus). Les 0,4 s d'avant l'appui sont gardées en mémoire, pour ne pas perdre le premier mot. Une question presque exacte est acceptée; un réglage (arrêt, pluie, conseils) demande la phrase exacte. Le tableau donne les phrases principales; la liste complète est dans « Voir toutes les commandes vocales ».

  | Commande | Français | English |
  |---|---|---|
  | Essence | combien d'essence · essence · niveau d'essence · carburant | how much fuel · fuel · fuel status |
  | Position | position · ma position · quelle position | position · my position · what position |
  | Écarts : voiture la plus proche sur la piste, puis celle du classement si ce n'est pas la même | écart devant · écart derrière · écarts (les deux) | gap ahead · gap behind · gaps |
  | Pilote devant / derrière (iRating, licence, SR) | qui est devant · info devant · pilote devant · qui est derrière · info derrière · pilote derrière | who is ahead · who is in front · driver ahead · who is behind · driver behind |
  | Position d'un pilote | position de Tremblay · où est Tremblay · position du 42 · où est le 42 · où est le numéro 42 | position of Smith · where is Smith · where is number 42 · where is car 42 |
  | Stratégie d'arrêt | stratégie · quand je m'arrête · quel tour pour l'arrêt | strategy · when do I pit · when should I box |
  | Où je ressors si je m'arrête à la fin du tour | où je ressors · sortie des stands · où je ressors si je m'arrête | where do I come out · pit exit · where do I rejoin |
  | Essence et pneus en même temps, ou non (retenu par série) | essence et pneus ensemble · essence puis pneus | fuel and tires together · fuel then tires |
  | Pneus : changer ou garder | conseil pneus · état des pneus | tire advice · tire status |
  | Météo | météo · la météo · est-ce qu'il pleut | weather · is it raining |
  | Annoncer la pluie prévue | pluie dans vingt minutes (2 à 5, puis par 5 jusqu'à 60) · annule la pluie | rain in twenty minutes · cancel the rain |
  | Rythme | mon rythme · comment est mon rythme | my pace · how is my pace |
  | Conseils de pilotage | où je perds du temps · où je peux m'améliorer · conseil de pilotage | where am I losing time · where can I improve · driving advice |
  | Conseils automatiques : couper, remettre | coupe les conseils · arrête les conseils · active les conseils | turn off advice · stop the advice · turn on advice |
  | Force du peloton (SOF) | force du peloton · niveau du peloton | strength of field · field strength |
  | Incidents (total de x, sorties de piste) | mes incidents · combien d'incidents · combien de sorties de piste | my incidents · how many incidents · incident count |
  | Dernier tour | dernier tour · temps du dernier tour | last lap · last lap time |
  | Meilleur tour | meilleur tour · temps du meilleur tour | best lap · best lap time |
  | Fin de course | tours restants · combien de tours · temps restant | laps remaining · how many laps · time remaining |
  | Radio | radio · test radio · tu m'entends | radio check · can you hear me |

  Position d'un pilote, et en course son écart avec toi (même catégorie) : nom, prénom ou les deux. La reconnaissance hors ligne ne connaît pas tous les noms : si le nom ne passe pas, donne le numéro.

  **Arrêt au stand** (réglé directement dans iRacing, l'ingénieur confirme) :

  | Réglage | Français | English |
  |---|---|---|
  | Pneus | quatre pneus · pneus gauche · pneus droite · pneus avant · pneus arrière · pas de pneus | four tires · left tires · right tires · front tires · rear tires · no tires |
  | Pressions (4 pneus, 1 à 5 psi) | pression plus deux · pression moins un | pressure up two · pressure down one |
  | Essence | plein d'essence · essence pour finir · ajoute vingt litres (5 à 90, par 5) · pas d'essence | fill up · fuel to finish · add twenty liters · no fuel |
  | Gommes | pneus pluie · pneus secs | wet tires · dry tires |
  | Autres | réparation rapide · pas de réparation · pare-brise · annule l'arrêt | fast repair · no fast repair · tear off · clear the stop |
  | Résumé | arrêt prévu · résumé de l'arrêt | pit plan · pit status |

- **Voix** : phrases rendues une fois en WAV par la voix Windows, puis jouées sans délai. Le spotter coupe tout; l'ingénieur attend son tour.

## Utilisation

Python 3.12. Pour les commandes vocales : `pip install -r requirements.txt` (vosk, sounddevice). Les modèles de reconnaissance (~40 Mo par langue) et la voix française Piper (~85 Mo) se téléchargent au premier lancement.

```
parametres.bat                           # double-clic : fenêtre de réglages (Démarrer, liste des commandes vocales)
lancer.bat                               # double-clic : en direct, pendant une session iRacing
python -m ingenieur                      # pareil, en ligne de commande
python -m ingenieur --lang en            # en anglais
python -m ingenieur --ptt F              # autre touche de push-to-talk (--no-ptt : sans commandes vocales)
python -m ingenieur --replay "C:\Users\...\Documents\iRacing\telemetry\FICHIER.ibt" --speed 10
python -m ingenieur --replay FICHIER.ibt --speed 0 --mute    # texte seulement, le plus vite possible
python -m unittest discover -s tests     # tests
```

Un seul ingénieur tourne à la fois : en démarrer un nouveau ferme l'ancien.

Les réglages (langue, touche du push-to-talk, commandes vocales, spotter, annonces d'essence et de stratégie, volume, vitesse de la voix) sont enregistrés dans `%LOCALAPPDATA%\IngenieurCourse\settings.json`. Les options en ligne de commande ont priorité.

La télémétrie en mémoire doit être activée dans iRacing (`irsdkEnableMem=1` dans `Documents\iRacing\app.ini`, c'est le cas par défaut).

## Voix : crédits

Pocket TTS, de Kyutai : programme sous licence MIT, modèle sous CC BY 4.0. Voix de [kyutai/tts-voices](https://huggingface.co/kyutai/tts-voices) : Estelle et Javert (CC0), Charles (VCTK, CC BY 4.0), Alba (Alba MacKenna; voir la page des voix pour sa licence).

## Limites connues

- Les fichiers `.ibt` ne contiennent que la voiture du pilote : le spotter (`CarLeftRight`) ne se teste qu'en direct ou par les tests unitaires.
- Sans accès à Internet au premier lancement, la voix française ne peut pas se télécharger : sans voix française dans Windows non plus, la voix parle anglais.
