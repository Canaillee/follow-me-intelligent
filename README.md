# Follow Me Intelligent

Intégration Home Assistant qui calcule la température **Follow Me** à envoyer à un mini-split
Midea (Elios, Moovair et autres modèles Midea) pour qu'il tienne vraiment la consigne.

La tête d'un mini-split mesure mal la température de la pièce. Le Follow Me corrige ça en lui
envoyant la vraie température. Mais la logique Midea laisse quand même la maison dériver de 1 à
2 °C sous la consigne par temps froid. Cette intégration choisit la valeur à envoyer pour
corriger cette dérive.

L'intégration **ne pilote pas** la thermopompe elle-même. Elle fournit un capteur
(`sensor.follow_me_intelligent_<nom>`) qu'un blueprint ou une automatisation Follow Me envoie à la
tête, par exemple par infrarouge avec un Broadlink.

## Installation

### Manuelle

1. Copier le dossier `custom_components/follow_me_intelligent` dans `/config/custom_components/`.
2. Redémarrer Home Assistant.
3. **Paramètres → Appareils et services → Ajouter une intégration → Follow Me Intelligent.**
4. Ajouter l'intégration une fois par tête.

### HACS (dépôt public seulement)

HACS → ⋮ → **Dépôts personnalisés** → coller l'adresse de ce dépôt, type **Intégration**.

## Configuration d'une tête

- **Capteur de température de la pièce** : la vraie température. Idéalement une moyenne de
  plusieurs thermostats ou capteurs qui réagissent à la même vitesse.
- **Tête** : l'entité `climate` du mini-split, pour lire sa consigne et son mode.
- **Température extérieure** (facultatif).
- **Intensité** : le profil de régulation (voir plus bas).

Ensuite, mettre `sensor.follow_me_intelligent_<nom>` dans le blueprint Follow Me de la tête.

## Profils

### Paliers (recommandé)

Une table simple, **relative à la consigne**. Exemple pour une consigne de 21 :

| Pièce | Valeur envoyée | Effet sur la Midea |
|---|---|---|
| 21,5 et plus pendant le délai réglé | 22 | arrêt |
| 21 à 21,4 | 21 | croisière |
| 20,5 à 20,9 | 20 | continue si elle tourne déjà |
| 20 à 20,4 | 19 | relance douce (~20 Hz) |
| sous 20 | 18 | poussée (~40 Hz), maintenue jusqu'à 20,5 |

Après un arrêt, il n'y a pas de relance forcée : la Midea repart d'elle-même quand la table envoie
consigne − 2.

### Léger, Moyen, Fort, Expert

Un régulateur PI : un « biais » est soustrait de la vraie température, à partir de l'écart
actuel, de l'écart accumulé dans le temps et du froid extérieur. Des règles d'arrêt retardé,
de relance après arrêt et de poussée maintenue s'y ajoutent. Le profil Expert permet de régler
kp, ki et k_ext.

## Réglages (Configurer)

| Réglage | Défaut | Rôle |
|---|---|---|
| Arrêter seulement si la pièce dépasse la consigne de | 1,0 °C | seuil d'envoi de consigne + 1 |
| … pendant au moins | 20 min | délai avant l'arrêt |
| … et seulement si la pièce monte encore | activé | sinon on garde la consigne (tendance sous 0,3 °C/h) |
| Capteurs supplémentaires | — | enregistrés dans le journal de données |
| Journal de données | activé | CSV toutes les 5 minutes |
| Pause si la pièce monte de plus de | 0,6 °C/h | profils PI seulement |
| Compensation extérieure à partir de | 5 °C | profils PI seulement |
| Durée minimale d'une poussée | 30 min | profils PI seulement |

## Entités créées (par tête)

| Entité | Rôle |
|---|---|
| `sensor.follow_me_intelligent_<nom>` | valeur entière à envoyer à la tête |
| `sensor.…_biais` | correction actuelle (profils PI) |
| `sensor.…_journal` | dernière décision, en français |
| `sensor.…_confort_aujourd_hui` / `…_confort_hier` | % du temps de chauffage à ±0,5 °C de la consigne |
| `switch.…_correction_active` | éteint : envoie la vraie température arrondie |
| `button.…_j_ai_chaud` | arrête la tête : envoie consigne + 1 pendant 5 minutes, puis reprend le calcul normal ; en Paliers, la tête repart quand la table envoie consigne − 2 |
| `button.…_remettre_le_biais_a_zero` | oublie la mémoire du biais |
| `button.…_telecharger_les_donnees` | zip des données de toutes les têtes, avec un lien valide 1 h dans une notification |

## Journal de données

Une ligne toutes les 5 minutes dans `/config/follow_me_intelligent/<tête>_<AAAA-MM>.csv` :
température de la pièce, consigne, valeur envoyée, détail du calcul, règle active, événements,
et une colonne par capteur supplémentaire. Pour une entité `climate` ajoutée comme capteur
supplémentaire, on enregistre aussi la température qu'elle affiche (la valeur Follow Me reçue),
sa consigne et son mode de ventilation.

## Versions

- **1.8.0** : bouton « J'ai chaud » pour forcer l'arrêt de la tête.
- **1.7.0** : icône de l'intégration ; l'arrêt n'a lieu que si la pièce monte encore ; si elle est stable ou redescend,
  on garde la consigne (option, activée par défaut).
- **1.6.0** : profil « Paliers » ; lien de téléchargement qui s'ouvre dans un nouvel onglet.
- **1.5.0** : arrêt retardé, relance après arrêt, poussée maintenue ; journal de données CSV ;
  bouton « Télécharger les données ».
- **1.4.0** : tendance calculée sur les 20 dernières minutes.
- **1.3.0** : anti-rebond d'une minute ; attributs figés entre deux envois.
- **1.2.0** : score de confort.
- **1.1.0** : capteur Journal.
- **1.0.0** : première version (régulateur PI).
