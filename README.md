# Ingénieur de course pour iRacing

Spotter et ingénieur de course à la voix, en français ou en anglais, avec commandes vocales (à venir).

## Ce qui fonctionne

- **Spotter** : voiture à gauche / à droite, trois de front (au milieu, à gauche, à droite), dégagé, « toujours là » si la voiture reste à côté. Se tait aux puits et à basse vitesse.
- **Ingénieur** : consommation moyenne d'essence (3 derniers tours valides) et autonomie en tours, annoncée à la ligne (aux 5 tours, puis à chaque tour sous 5 tours d'essence). Les tours au stand, les ravitaillements, les resets et la voiture arrêtée sont écartés de la moyenne.
- **Voix** : phrases rendues une fois en WAV par la voix Windows, puis jouées sans délai. Le spotter coupe tout; l'ingénieur attend son tour.

## Utilisation

Python 3.12, rien d'autre à installer pour l'instant.

```
lancer.bat                               # double-clic : en direct, pendant une session iRacing
python -m ingenieur                      # pareil, en ligne de commande
python -m ingenieur --lang en            # en anglais
python -m ingenieur --replay "C:\Users\...\Documents\iRacing\telemetry\FICHIER.ibt" --speed 10
python -m ingenieur --replay FICHIER.ibt --speed 0 --mute    # texte seulement, le plus vite possible
python -m unittest discover -s tests     # tests
```

La télémétrie en mémoire doit être activée dans iRacing (`irsdkEnableMem=1` dans `Documents\iRacing\app.ini`, c'est le cas par défaut).

## Limites connues

- Les fichiers `.ibt` ne contiennent que la voiture du pilote : le spotter (`CarLeftRight`) ne se teste qu'en direct ou par les tests unitaires.
- Sans voix française installée dans Windows, la voix parle anglais (prochain incrément : voix française).
