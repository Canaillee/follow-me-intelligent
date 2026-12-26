"""Constantes de Follow Me Intelligent."""

DOMAIN = "follow_me_intelligent"
STORAGE_VERSION = 1

CONF_TEMP_SENSOR = "temp_sensor"
CONF_CLIMATE = "climate_entity"
CONF_OUTDOOR = "outdoor_sensor"
CONF_PROFILE = "profile"
CONF_PERIOD = "period_min"
CONF_EXT_REF = "ext_ref"
CONF_RISE_RATE = "rise_rate"

# Paramètres du régulateur
CONF_KP = "kp"            # biais par °C d'écart actuel
CONF_KI = "ki"            # biais par °C·h d'écart accumulé
CONF_KEXT = "k_ext"       # biais par °C sous la température de référence extérieure
CONF_BIAS_MAX = "bias_max"  # biais maximal (°C)
CONF_ACC_MAX = "acc_max"    # écart accumulé maximal (°C·h)

PARAM_KEYS = (CONF_KP, CONF_KI, CONF_KEXT, CONF_BIAS_MAX, CONF_ACC_MAX)

PROFILES: dict[str, dict[str, float]] = {
    "leger": {CONF_KP: 0.3, CONF_KI: 0.3, CONF_KEXT: 0.03, CONF_BIAS_MAX: 2.0, CONF_ACC_MAX: 4.0},
    "moyen": {CONF_KP: 0.5, CONF_KI: 0.5, CONF_KEXT: 0.05, CONF_BIAS_MAX: 3.0, CONF_ACC_MAX: 5.0},
    "fort": {CONF_KP: 0.7, CONF_KI: 0.8, CONF_KEXT: 0.07, CONF_BIAS_MAX: 3.0, CONF_ACC_MAX: 4.0},
}
PROFILE_OPTIONS = ["leger", "moyen", "fort", "paliers", "expert"]

DEFAULT_PROFILE = "moyen"
DEFAULT_PERIOD = 5          # minutes entre deux ajustements du biais
DEFAULT_EXT_REF = 5.0       # °C : la compensation extérieure commence sous cette température
DEFAULT_RISE_RATE = 0.6     # °C/h : au-dessus, on n'accumule plus (la pièce remonte déjà)

ACC_MIN = -1.0              # l'écart accumulé ne descend pas plus bas (évite la paresse au retour du froid)
RATE_WINDOW_MIN = 20        # tendance = variation sur les 20 dernières minutes
HISTORY_MAX_MIN = 30        # minutes d'historique conservées
DEBOUNCE_S = 60             # secondes de stabilité avant de publier une nouvelle valeur

# --- v1.5 : règles d'arrêt, de relance et de poussée -------------------------
CONF_STOP_MARGIN = "stop_margin"      # °C au-dessus de la consigne avant d'arrêter
CONF_STOP_DELAY = "stop_delay_min"    # minutes à ce niveau avant d'arrêter
CONF_PUSH_HOLD = "push_hold_min"      # durée minimale d'une poussée
DEFAULT_STOP_MARGIN = 1.0
DEFAULT_STOP_DELAY = 20
DEFAULT_PUSH_HOLD = 30
PUSH_EXIT_MARGIN = 0.3                # la poussée se termine aussi à consigne − 0,3
RELANCE_HOLD_MIN = 10                 # durée d'envoi de consigne − 2 après un arrêt

# --- v1.5 : journal de données ---------------------------------------------------
CONF_EXTRA = "extra_entities"         # entités supplémentaires à enregistrer
CONF_DATALOG = "data_log"             # écrire le journal de données CSV
DEFAULT_DATALOG = True
DATA_DIR = "follow_me_intelligent"    # dossier dans /config
EXPORT_SUBDIR = "exports"
EXPORT_URL = "/api/follow_me_intelligent/export/{filename}"
EXPORT_LINK_HOURS = 1
EXPORT_KEEP = 3

# --- v1.6 : profil « Paliers » (table simple, relative à la consigne) ------------
PROFILE_PALIERS = "paliers"
PALIER_PUSH_BELOW = 1.0     # sous consigne − 1,0 : poussée (consigne − 3)
PALIER_RELANCE_BELOW = 0.5  # consigne − 1,0 à − 0,6 : consigne − 2
PALIER_PUSH_EXIT = 0.5      # la poussée est maintenue jusqu'à consigne − 0,5

# --- v1.7 : arrêter seulement si la pièce monte encore -----------------------------
CONF_STOP_RISING = "stop_only_if_rising"  # sinon on garde la consigne
DEFAULT_STOP_RISING = True
STOP_RISE_MIN = 0.3         # °C/h : sous cette tendance, la pièce est jugée stable

# --- v1.8 : bouton « J'ai chaud » --------------------------------------------------
MANUAL_STOP_MIN = 5         # minutes d'envoi de consigne + 1 après un appui
