"""Régulateur PI qui calcule la température Follow Me à envoyer à la tête."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .comfort import ComfortTracker
from .datalog import DataLog
from .const import (
    PALIER_PUSH_BELOW,
    PALIER_PUSH_EXIT,
    PALIER_RELANCE_BELOW,
    PROFILE_PALIERS,
    CONF_DATALOG,
    CONF_EXTRA,
    CONF_PUSH_HOLD,
    CONF_STOP_DELAY,
    CONF_STOP_MARGIN,
    CONF_STOP_RISING,
    DEFAULT_STOP_RISING,
    STOP_RISE_MIN,
    DEFAULT_DATALOG,
    DEFAULT_PUSH_HOLD,
    DEFAULT_STOP_DELAY,
    DEFAULT_STOP_MARGIN,
    PUSH_EXIT_MARGIN,
    MANUAL_STOP_MIN,
    RELANCE_HOLD_MIN,
    DEBOUNCE_S,
    ACC_MIN,
    CONF_CLIMATE,
    CONF_EXT_REF,
    CONF_OUTDOOR,
    CONF_PERIOD,
    CONF_PROFILE,
    CONF_RISE_RATE,
    CONF_TEMP_SENSOR,
    DEFAULT_EXT_REF,
    DEFAULT_PERIOD,
    DEFAULT_PROFILE,
    DEFAULT_RISE_RATE,
    DOMAIN,
    HISTORY_MAX_MIN,
    PARAM_KEYS,
    PROFILES,
    RATE_WINDOW_MIN,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class Params:
    """Paramètres effectifs du régulateur."""

    kp: float
    ki: float
    k_ext: float
    bias_max: float
    acc_max: float
    ext_ref: float
    rise_rate: float
    stop_margin: float
    stop_delay: timedelta
    push_hold: timedelta


def get_params(cfg: dict[str, Any]) -> Params:
    """Construit les paramètres à partir du profil (ou des valeurs expert)."""
    profile = cfg.get(CONF_PROFILE, DEFAULT_PROFILE)
    base = PROFILES.get(profile, PROFILES[DEFAULT_PROFILE])
    if profile == "expert":
        values = {k: float(cfg.get(k, PROFILES[DEFAULT_PROFILE][k])) for k in PARAM_KEYS}
    else:
        values = dict(base)
    return Params(
        **values,
        ext_ref=float(cfg.get(CONF_EXT_REF, DEFAULT_EXT_REF)),
        rise_rate=float(cfg.get(CONF_RISE_RATE, DEFAULT_RISE_RATE)),
        stop_margin=float(cfg.get(CONF_STOP_MARGIN, DEFAULT_STOP_MARGIN)),
        stop_delay=timedelta(minutes=float(cfg.get(CONF_STOP_DELAY, DEFAULT_STOP_DELAY))),
        push_hold=timedelta(minutes=float(cfg.get(CONF_PUSH_HOLD, DEFAULT_PUSH_HOLD))),
    )


def clamp(value: float, low: float, high: float) -> float:
    """Borne une valeur."""
    return max(low, min(high, value))


MODES_FR = {"heat": "chauffage", "cool": "climatisation", "off": "arrêt", "fan_only": "ventilation", "dry": "déshumidification", "auto": "auto", "heat_cool": "auto"}


def fmt(value: float) -> str:
    """Nombre à 1 décimale avec virgule (21 -> 21, 19.25 -> 19,3)."""
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def directional_round(value: float, setpoint: float | None) -> int:
    """Arrondi qui s'éloigne de la consigne (même logique que l'ancien template).

    Sous la consigne : 20,5 -> 20 ; au-dessus : 22,5 -> 23.
    """
    if setpoint is None or value == setpoint:
        return math.floor(value + 0.5)
    if value > setpoint:
        return math.floor(value + 0.5)
    return math.ceil(value - 0.5)


class FollowMeController:
    """Calcule le biais et la valeur Follow Me pour une tête."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        self.temp_entity: str = cfg[CONF_TEMP_SENSOR]
        self.climate_entity: str = cfg[CONF_CLIMATE]
        self.outdoor_entity: str | None = cfg.get(CONF_OUTDOOR) or None
        self.period = timedelta(minutes=int(cfg.get(CONF_PERIOD, DEFAULT_PERIOD)))
        self.params = get_params(cfg)
        self.paliers: bool = cfg.get(CONF_PROFILE) == PROFILE_PALIERS
        self.stop_only_rising: bool = bool(cfg.get(CONF_STOP_RISING, DEFAULT_STOP_RISING))

        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self.bias: float = 0.0
        self.acc: float = 0.0
        self.enabled: bool = True
        self._prev_error: float | None = None

        self.output: int | None = None
        self.value_before_rounding: float | None = None
        self.room_temp: float | None = None
        self.setpoint: float | None = None
        self.diag: dict[str, Any] = {"etat": "démarrage"}

        self._history: deque[tuple[datetime, float]] = deque()
        self._last_tick: datetime | None = None
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []

        # Journal lisible
        self.journal: str | None = None
        self.journal_history: deque[str] = deque(maxlen=20)
        self._pending_msgs: list[str] = []
        self._prev_reason: str | None = None
        self._prev_output: int | None = None
        self._prev_setpoint: float | None = None
        self._prev_mode: str | None = None
        self._started = False
        self._debounce_unsub: Callable[[], None] | None = None
        self.published: dict[str, Any] = {}
        self.comfort = ComfortTracker()

        # Règles v1.5 : "" (aucune), "poussee", "arret", "relance"
        self.rule: str = ""
        self._rule_since: datetime | None = None
        self._push_level: int | None = None
        self._above_since: datetime | None = None
        self._hold_logged = False  # « stable : on garde la consigne » déjà écrit

        # Bouton « J'ai chaud » : minuterie de l'arrêt forcé (None = inactif)
        self._manual_unsub: Callable[[], None] | None = None

        # Journal de données
        self.extra_entities: list[str] = list(cfg.get(CONF_EXTRA) or [])
        self.datalog: DataLog | None = (
            DataLog(hass, entry.title, self.extra_entities)
            if cfg.get(CONF_DATALOG, DEFAULT_DATALOG)
            else None
        )
        self._row_events: list[str] = []

    # ------------------------------------------------------------------ cycle de vie
    async def async_start(self) -> None:
        """Charge l'état sauvegardé et démarre l'écoute."""
        data = await self._store.async_load()
        if data:
            self.bias = float(data.get("bias", 0.0))
            self.acc = float(data.get("acc", 0.0))
            self.enabled = bool(data.get("enabled", True))
            prev = data.get("prev_error")
            self._prev_error = float(prev) if prev is not None else None
            self.comfort.load(data.get("comfort"))
            self.rule = data.get("rule", "") or ""
            since = data.get("rule_since")
            self._rule_since = dt_util.parse_datetime(since) if since else None
            self._push_level = data.get("push_level")
            if self.rule and self._rule_since is None:
                self.rule = ""

        entities = [e for e in (self.temp_entity, self.climate_entity, self.outdoor_entity) if e]
        self._unsubs.append(
            async_track_state_change_event(self.hass, entities, self._on_state_change)
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._on_tick, self.period)
        )
        self._unsubs.append(
            async_track_time_change(self.hass, self._on_midnight, hour=0, minute=0, second=5)
        )
        t = self._read_float(self.temp_entity)
        if t is not None:
            self._add_history(dt_util.utcnow(), t)
        self._log(
            f"Démarrage (biais restauré : {fmt(self.bias)} °C"
            + ("" if self.enabled else ", correction désactivée")
            + ")"
        )
        self._recompute_output()
        self._started = True

    async def async_stop(self) -> None:
        """Arrête l'écoute et sauvegarde."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._cancel_debounce()
        self._cancel_manual_stop()
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        return {
            "bias": self.bias,
            "acc": self.acc,
            "enabled": self.enabled,
            "prev_error": self._prev_error,
            "comfort": self.comfort.to_dict(),
            "rule": self.rule,
            "rule_since": self._rule_since.isoformat() if self._rule_since else None,
            "push_level": self._push_level,
        }

    def _save_later(self) -> None:
        self._store.async_delay_save(self._data, 30)

    # ------------------------------------------------------------------ abonnés
    @callback
    def async_add_listener(self, update_callback: Callable[[], None]) -> Callable[[], None]:
        """Ajoute une entité à prévenir lors d'un changement."""
        self._listeners.append(update_callback)

        @callback
        def remove() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return remove

    @callback
    def _notify(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()

    # ------------------------------------------------------------------ lecture des entités
    def _read_float(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        raw: Any = state.state
        if entity_id.startswith("weather."):
            raw = state.attributes.get("temperature")
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    def _read_climate(self) -> tuple[str | None, float | None]:
        state = self.hass.states.get(self.climate_entity)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None, None
        try:
            sp = float(state.attributes.get("temperature"))
        except (TypeError, ValueError):
            sp = None
        return state.state, sp

    def _add_history(self, when: datetime, temp: float) -> None:
        self._history.append((when, temp))
        limit = when - timedelta(minutes=HISTORY_MAX_MIN)
        # On garde la mesure qui était en vigueur au début de la fenêtre.
        while len(self._history) > 1 and self._history[1][0] <= limit:
            self._history.popleft()

    def _rate(self, now: datetime) -> float | None:
        """Tendance récente de la pièce, en °C/h.

        Compare la température actuelle à celle qui était en vigueur il y a
        RATE_WINDOW_MIN minutes (et non à la plus vieille mesure gardée).
        """
        if not self._history:
            return None
        target = now - timedelta(minutes=RATE_WINDOW_MIN)
        if self._history[0][0] > target:
            return None  # pas encore assez d'historique
        then_temp = self._history[0][1]
        for when, temp in self._history:
            if when <= target:
                then_temp = temp
            else:
                break
        newest_temp = self._history[-1][1]
        return (newest_temp - then_temp) / (RATE_WINDOW_MIN / 60)

    # ------------------------------------------------------------------ événements
    @callback
    def _on_state_change(self, event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == self.temp_entity:
            t = self._read_float(self.temp_entity)
            if t is not None:
                self._add_history(dt_util.utcnow(), t)
        self._recompute_output()

    @callback
    def _on_midnight(self, _now: datetime) -> None:
        self._recompute_output()

    @callback
    def _on_tick(self, _now: datetime) -> None:
        self.async_update_bias(dt_util.utcnow())

    # ------------------------------------------------------------------ régulation
    @callback
    def async_update_bias(self, now: datetime) -> None:
        """Ajuste le biais (appelé à chaque période)."""
        period_h = self.period.total_seconds() / 3600
        if self._last_tick is None:
            dt_h = period_h
        else:
            dt_h = clamp((now - self._last_tick).total_seconds() / 3600, 0, 2 * period_h)
        self._last_tick = now

        p = self.params
        t = self._read_float(self.temp_entity)
        mode, sp = self._read_climate()
        t_ext = self._read_float(self.outdoor_entity)
        rate = self._rate(now)

        diag: dict[str, Any] = {
            "tendance_c_par_h": round(rate, 2) if rate is not None else None,
            "temperature_exterieure": t_ext,
        }

        if t is None or sp is None:
            reason = "en attente : données manquantes"
        elif mode != HVACMode.HEAT:
            reason = "en attente : hors mode chauffage"
        elif not self.enabled:
            reason = "en attente : correction désactivée"
        elif self.paliers:
            reason = "paliers"
            self.bias = 0.0
            diag["erreur"] = round(sp - t, 2)
        else:
            error = sp - t
            reason = "régulation active"
            acc = self.acc

            if error > 0 and rate is not None and rate >= p.rise_rate:
                reason = "pause : la pièce remonte déjà"
            else:
                # La pièce vient de dépasser la consigne : on vide la moitié de la mémoire.
                if error < 0 and acc > 0 and self._prev_error is not None and self._prev_error >= 0:
                    acc /= 2
                # Au-dessus de la consigne, la mémoire se vide 2 fois plus vite qu'elle se remplit.
                acc += error * dt_h * (2.0 if error < 0 else 1.0)
                acc = clamp(acc, ACC_MIN, p.acc_max)

            p_term = p.kp * error
            ext_term = p.k_ext * max(0.0, p.ext_ref - t_ext) if t_ext is not None else 0.0
            raw = p_term + p.ki * acc + ext_term

            # Anti-emballement : ne pas accumuler quand le biais est déjà à sa limite.
            if (raw > p.bias_max and acc > self.acc) or (raw < 0 and acc < self.acc):
                acc = self.acc
                raw = p_term + p.ki * acc + ext_term
                reason += " (limite atteinte)"

            self.acc = acc
            self.bias = round(clamp(raw, 0.0, p.bias_max), 2)
            self._prev_error = error
            diag.update(
                erreur=round(error, 2),
                terme_p=round(p_term, 2),
                terme_i=round(p.ki * acc, 2),
                terme_ext=round(ext_term, 2),
            )

        diag["etat"] = reason
        base_reason = reason.replace(" (limite atteinte)", "")
        if base_reason != self._prev_reason:
            msg = reason[0].upper() + reason[1:]
            if base_reason.startswith("pause") and rate is not None:
                msg += f" (+{fmt(rate)} °C/h), la mémoire est gelée"
            elif base_reason == "régulation active" and self._prev_reason is not None:
                msg = "Reprend la régulation"
            elif base_reason == "paliers":
                msg = "Mode paliers actif"
            self._log(msg)
            self._prev_reason = base_reason
        _LOGGER.debug(
            "%s : t=%s sp=%s ext=%s tendance=%s biais=%s acc=%s état=%s",
            self.entry.title, t, sp, t_ext, rate, self.bias, self.acc, reason,
        )
        diag["erreur_accumulee"] = round(self.acc, 3)
        diag["derniere_mise_a_jour"] = now.isoformat()
        diag["regle_active"] = self.active_rule or "aucune"
        self.diag = diag
        self._save_later()
        self._recompute_output()
        self.diag["regle_active"] = self.active_rule or "aucune"
        self._write_data_row(now)

    @callback
    def _cancel_debounce(self) -> None:
        if self._debounce_unsub is not None:
            self._debounce_unsub()
            self._debounce_unsub = None

    @callback
    def _on_debounce(self, _now: datetime) -> None:
        self._debounce_unsub = None
        self._recompute_output(force=True)

    @callback
    def _recompute_output(self, force: bool = False) -> None:
        t = self._read_float(self.temp_entity)
        mode, sp = self._read_climate()
        self.room_temp = t
        self.setpoint = sp

        # L'arrêt forcé n'a de sens qu'en chauffage.
        if mode is not None and mode != HVACMode.HEAT:
            self._cancel_manual_stop()

        now = dt_util.utcnow()
        self.comfort.sample(now, t, sp, mode == HVACMode.HEAT)
        day = self.comfort.rollover(now)
        if day is not None:
            day_fr = f"{day['date'][8:10]}/{day['date'][5:7]}" if day.get("date") else "jour précédent"
            if day["score"] is not None:
                self._log(
                    f"Confort du {day_fr} : {day['score']} % dans la cible "
                    f"(sous : {day['sous_la_cible']}, au-dessus : {day['au_dessus_de_la_cible']})"
                )
            else:
                self._log(f"Confort du {day_fr} : pas assez de chauffage pour un score")
            self._save_later()
        if t is None:
            candidate = None
            self.value_before_rounding = None
        else:
            apply_bias = self.enabled and mode == HVACMode.HEAT
            value = t - self.bias if apply_bias else t
            self.value_before_rounding = round(value, 2)
            candidate = directional_round(value, sp)
            if self._manual_unsub is not None and sp is not None:
                candidate = int(round(sp)) + 1
            elif apply_bias and sp is not None and self.paliers:
                candidate = self._apply_paliers(now, t, sp)
            elif apply_bias and sp is not None:
                candidate = self._apply_rules(now, t, sp, candidate)
            else:
                self._clear_rules()

        # Anti-rebond : une nouvelle valeur doit rester stable DEBOUNCE_S avant d'être publiée,
        # sauf au démarrage, sur changement de consigne/mode, ou action manuelle.
        immediate = (
            force
            or self.output is None
            or mode != self._prev_mode
            or sp != self._prev_setpoint
        )
        if candidate == self.output:
            self._cancel_debounce()
        elif immediate:
            self._cancel_debounce()
            self.output = candidate
        elif self._debounce_unsub is None:
            self._debounce_unsub = async_call_later(self.hass, DEBOUNCE_S, self._on_debounce)

        if self._started:
            if mode is not None and self._prev_mode is not None and mode != self._prev_mode:
                self._log(f"La tête passe en mode {MODES_FR.get(mode, mode)}")
            if sp is not None and self._prev_setpoint is not None and sp != self._prev_setpoint:
                self._log(f"Nouvelle consigne : {fmt(sp)} °C")
        if self.output is not None and self.output != self._prev_output and t is not None:
            sent = f"Envoie {self.output} °C (pièce {fmt(t)}"
            if sp is not None:
                sent += f", consigne {fmt(sp)}"
            if self.enabled and mode == HVACMode.HEAT and self.paliers and sp is not None:
                off = self.output - int(round(sp))
                sent += f", palier {off:+d})".replace("-", "−") if off else ", palier 0)"
            elif self.enabled and mode == HVACMode.HEAT:
                sent += f", biais {fmt(self.bias)})"
            else:
                sent += ", sans biais)"
            self._log(sent)
        elif self.output is None and self._prev_output is not None:
            self._log("Température de la pièce indisponible")
        if immediate or self.output != self._prev_output or not self.published:
            self.published = {
                "temperature_piece": t,
                "consigne": sp,
                "biais_applique": self.bias if self.enabled and mode == HVACMode.HEAT else 0.0,
                "valeur_avant_arrondi": self.value_before_rounding,
            }
        self._prev_output = self.output
        self._prev_setpoint = sp
        if mode is not None:
            self._prev_mode = mode

        if self._pending_msgs:
            self.journal = " · ".join(self._pending_msgs)[:255]
            stamp = dt_util.as_local(dt_util.utcnow()).strftime("%d/%m %H:%M")
            for msg in self._pending_msgs:
                self.journal_history.appendleft(f"{stamp} – {msg}")
            self._pending_msgs.clear()
        self._notify()

    def _log(self, message: str) -> None:
        """Ajoute un message au journal (publié au prochain recalcul)."""
        self._pending_msgs.append(message)
        self._row_events.append(message)

    # ------------------------------------------------------------------ v1.7
    @callback
    def _stop_allowed(self, now: datetime, t: float, stop_ok: bool) -> bool:
        """Le délai d'arrêt est écoulé : arrête-t-on vraiment ?

        Avec l'option « arrêter seulement si la pièce monte encore », on garde
        la consigne tant que la pièce est stable ou redescend (tendance sous
        STOP_RISE_MIN °C/h, ou pas encore assez d'historique).
        """
        if self._above_since is None:
            self._hold_logged = False
        if not stop_ok:
            return False
        if not self.stop_only_rising:
            return True
        rate = self._rate(now)
        if rate is not None and rate >= STOP_RISE_MIN:
            self._hold_logged = False
            return True
        if not self._hold_logged:
            trend = f" ({fmt(rate)} °C/h)" if rate is not None else ""
            self._log(f"Pièce à {fmt(t)} mais stable{trend} : on garde la consigne")
            self._hold_logged = True
        return False

    # ------------------------------------------------------------------ règles v1.5
    @callback
    def _clear_rules(self) -> None:
        if self.rule:
            self.rule = ""
            self._rule_since = None
            self._push_level = None
            self._save_later()
        self._above_since = None

    @callback
    def _set_rule(self, rule: str, now: datetime) -> None:
        self.rule = rule
        self._rule_since = now
        self._save_later()

    @callback
    def _apply_rules(self, now: datetime, t: float, sp: float, candidate: int) -> int:
        """Règles qui corrigent la valeur calculée par le PI.

        1. Arrêt (consigne + 1) seulement si la pièce reste à consigne + marge
           pendant le délai réglé ; sinon on plafonne à la consigne.
        2. Après un arrêt, dès que la pièce revient à la consigne, on envoie
           consigne − 2 pour relancer la Midea (elle ne repart pas d'elle-même).
        3. Une poussée (consigne − 3 ou moins) est maintenue au moins la durée
           réglée, ou jusqu'à consigne − 0,3.
        """
        p = self.params
        spi = int(round(sp))

        if t >= sp + p.stop_margin - 1e-9:
            if self._above_since is None:
                self._above_since = now
        else:
            self._above_since = None
        stop_ok = (
            p.stop_delay.total_seconds() >= 0
            and self._above_since is not None
            and now - self._above_since >= p.stop_delay
        )
        if self.rule != "arret":
            stop_ok = self._stop_allowed(now, t, stop_ok)

        # 1. Arrêt en cours
        if self.rule == "arret":
            if t <= sp:
                self._set_rule("relance", now)
                self._log(f"Relance après arrêt : pièce revenue à {fmt(t)}")
            else:
                return max(candidate, spi + 1)

        # 2. Relance après arrêt
        if self.rule == "relance":
            if self._rule_since is not None and now - self._rule_since < timedelta(minutes=RELANCE_HOLD_MIN):
                return min(candidate, spi - 2)
            self._clear_rules()

        # Arrêt autorisé ?
        if stop_ok:
            self._set_rule("arret", now)
            minutes = round(p.stop_delay.total_seconds() / 60)
            self._log(f"Arrêt : pièce à {fmt(t)} depuis {minutes} min (consigne + {fmt(p.stop_margin)})")
            return max(candidate, spi + 1)

        # 3. Poussée
        if self.rule == "poussee":
            elapsed = now - self._rule_since if self._rule_since else p.push_hold
            if elapsed >= p.push_hold or t >= sp - PUSH_EXIT_MARGIN:
                self._log(f"Fin de poussée : pièce {fmt(t)} après {round(elapsed.total_seconds() / 60)} min")
                self._clear_rules()
            else:
                level = self._push_level if self._push_level is not None else spi - 3
                return min(candidate, level)
        if candidate <= spi - 3 and p.push_hold.total_seconds() > 0:
            self._set_rule("poussee", now)
            self._push_level = candidate
            self._log(
                f"Poussée : pièce {fmt(t)}, maintenue jusqu'à {fmt(sp - PUSH_EXIT_MARGIN)} "
                f"ou {round(p.push_hold.total_seconds() / 60)} min"
            )
            return candidate

        # Pas d'arrêt prématuré : au-dessus de la consigne, on envoie la consigne.
        if candidate > spi:
            return spi
        return candidate

    # ------------------------------------------------------------------ profil Paliers (v1.6)
    @callback
    def _apply_paliers(self, now: datetime, t: float, sp: float) -> int:
        """Table simple, relative à la consigne (exemple pour une consigne de 21) :

        - 21,5 et plus pendant le délai réglé  -> 22 (arrêt)
        - 21 à 21,4                             -> 21
        - 20,5 à 20,9                           -> 20
        - 20 à 20,4                             -> 19 (relance douce)
        - sous 20                               -> 18 (poussée, maintenue jusqu'à 20,5)

        Pas de relance automatique après un arrêt : la Midea repart d'elle-même
        quand la table envoie consigne − 2 (pièce à 20).
        """
        p = self.params
        spi = int(round(sp))
        d = t - sp
        eps = 1e-9

        if self.rule not in ("", "arret", "poussee"):
            self._clear_rules()

        if d >= p.stop_margin - eps:
            if self._above_since is None:
                self._above_since = now
        else:
            self._above_since = None
        stop_ok = self._above_since is not None and now - self._above_since >= p.stop_delay
        if self.rule != "arret":
            stop_ok = self._stop_allowed(now, t, stop_ok)

        # Arrêt
        if self.rule == "arret":
            if d >= p.stop_margin - eps:
                return spi + 1
            self._clear_rules()
            self._log(
                f"Fin de l'arrêt : pièce {fmt(t)}, la Midea repartira à {fmt(sp - PALIER_PUSH_BELOW)}"
            )
        elif stop_ok:
            self._set_rule("arret", now)
            minutes = round(p.stop_delay.total_seconds() / 60)
            self._log(f"Arrêt : pièce à {fmt(t)} depuis {minutes} min (consigne + {fmt(p.stop_margin)})")
            return spi + 1

        # Poussée
        if self.rule == "poussee":
            if t >= sp - PALIER_PUSH_EXIT - eps:
                elapsed = now - self._rule_since if self._rule_since else timedelta(0)
                self._log(f"Fin de poussée : pièce {fmt(t)} après {round(elapsed.total_seconds() / 60)} min")
                self._clear_rules()
            else:
                return spi - 3
        if d < -PALIER_PUSH_BELOW - eps:
            self._set_rule("poussee", now)
            self._log(
                f"Poussée : pièce {fmt(t)} sous {fmt(sp - PALIER_PUSH_BELOW)}, "
                f"maintenue jusqu'à {fmt(sp - PALIER_PUSH_EXIT)}"
            )
            return spi - 3

        # Table
        if d < -PALIER_RELANCE_BELOW - eps:
            return spi - 2
        if d < -eps:
            return spi - 1
        return spi

    # ------------------------------------------------------------------ journal de données
    @callback
    def _write_data_row(self, now: datetime) -> None:
        if self.datalog is None:
            self._row_events.clear()
            return
        mode, sp = self._read_climate()
        d = self.diag
        row: dict[str, Any] = {
            "horodatage": dt_util.as_local(now).strftime("%Y-%m-%d %H:%M:%S"),
            "piece": self.room_temp,
            "consigne": sp,
            "mode": mode,
            "envoye": self.output,
            "valeur_avant_arrondi": self.value_before_rounding,
            "biais": self.bias,
            "terme_p": d.get("terme_p"),
            "terme_i": d.get("terme_i"),
            "terme_ext": d.get("terme_ext"),
            "erreur_accumulee": d.get("erreur_accumulee"),
            "tendance_c_par_h": d.get("tendance_c_par_h"),
            "exterieur": d.get("temperature_exterieure"),
            "etat": d.get("etat"),
            "regle": self.active_rule,
            "correction": "on" if self.enabled else "off",
            "evenements": " | ".join(self._row_events),
        }
        self._row_events.clear()
        self.datalog.async_write(row)

    # ------------------------------------------------------------------ v1.8 : « J'ai chaud »
    @property
    def active_rule(self) -> str:
        """Règle en cours, arrêt forcé compris ("" = aucune)."""
        return "arret_manuel" if self._manual_unsub is not None else self.rule

    @callback
    def _cancel_manual_stop(self) -> None:
        if self._manual_unsub is not None:
            self._manual_unsub()
            self._manual_unsub = None

    @callback
    def async_manual_stop(self) -> None:
        """Envoie consigne + 1 pendant MANUAL_STOP_MIN minutes pour arrêter la tête.

        Ensuite, le calcul normal reprend. La Midea reste arrêtée d'elle-même
        tant qu'elle ne reçoit pas consigne − 2. Un nouvel appui repart à zéro.
        """
        mode, sp = self._read_climate()
        if mode != HVACMode.HEAT or sp is None:
            raise HomeAssistantError("« J'ai chaud » fonctionne seulement quand la tête est en chauffage.")
        if self._read_float(self.temp_entity) is None:
            raise HomeAssistantError("Température de la pièce indisponible : impossible d'arrêter la tête.")
        self._cancel_manual_stop()
        if self.rule in ("poussee", "relance"):
            self._clear_rules()
        self._manual_unsub = async_call_later(
            self.hass, MANUAL_STOP_MIN * 60, self._on_manual_stop_end
        )
        self._log(f"J'ai chaud : arrêt forcé pendant {MANUAL_STOP_MIN} min")
        self._recompute_output(force=True)

    @callback
    def _on_manual_stop_end(self, _now: datetime) -> None:
        self._manual_unsub = None
        self._log("Fin de l'arrêt forcé : retour au calcul normal")
        self._recompute_output(force=True)

    # ------------------------------------------------------------------ commandes
    @callback
    def async_set_enabled(self, enabled: bool) -> None:
        """Active ou désactive la correction."""
        self.enabled = enabled
        self._log("Correction activée" if enabled else "Correction désactivée : envoie la vraie température")
        self._save_later()
        self._recompute_output(force=True)

    @callback
    def async_reset(self) -> None:
        """Remet le biais et la mémoire à zéro."""
        self._log(f"Biais remis à zéro (était {fmt(self.bias)} °C)")
        self.bias = 0.0
        self.acc = 0.0
        self._prev_error = None
        self.diag = {**self.diag, "etat": "remis à zéro", "erreur_accumulee": 0.0}
        self._save_later()
        self._recompute_output(force=True)
