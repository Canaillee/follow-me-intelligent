"""Score de confort : % du temps de chauffage passé à ±0,5 °C de la consigne."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

TOLERANCE = 0.5                 # °C autour de la consigne
MAX_GAP_S = 15 * 60             # un trou plus long (redémarrage) n'est pas compté
MIN_MEASURED_S = 10 * 60        # moins de 10 min de chauffage : pas de score


def duration_fr(seconds: float) -> str:
    """1 h 05, 45 min."""
    minutes = int(round(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d}"


class ComfortTracker:
    """Compte, pour la journée en cours, le temps dans la cible, sous et au-dessus."""

    def __init__(self) -> None:
        self.day: str | None = None
        self.yesterday: dict[str, Any] | None = None
        self._last_time: datetime | None = None
        self._last_snapshot: tuple[float | None, float | None, bool] | None = None
        self._reset()

    def _reset(self) -> None:
        self.measured = 0.0
        self.inside = 0.0
        self.below = 0.0
        self.above = 0.0
        self.dev_sum = 0.0
        self.worst_below: float | None = None
        self.worst_above: float | None = None

    # ------------------------------------------------------------------ sauvegarde
    def to_dict(self) -> dict[str, Any]:
        return {
            "day": self.day,
            "measured": self.measured,
            "inside": self.inside,
            "below": self.below,
            "above": self.above,
            "dev_sum": self.dev_sum,
            "worst_below": self.worst_below,
            "worst_above": self.worst_above,
            "yesterday": self.yesterday,
        }

    def load(self, data: dict[str, Any] | None) -> None:
        if not data:
            return
        self.day = data.get("day")
        for key in ("measured", "inside", "below", "above", "dev_sum"):
            setattr(self, key, float(data.get(key, 0.0)))
        self.worst_below = data.get("worst_below")
        self.worst_above = data.get("worst_above")
        self.yesterday = data.get("yesterday")

    # ------------------------------------------------------------------ mesure
    def sample(self, now: datetime, t: float | None, sp: float | None, heating: bool) -> None:
        """Compte le temps écoulé depuis le dernier échantillon avec l'état précédent."""
        if self.day is None:
            self.day = dt_util.as_local(now).date().isoformat()
        if self._last_time is not None and self._last_snapshot is not None:
            dt_s = (now - self._last_time).total_seconds()
            if 0 < dt_s <= MAX_GAP_S:
                self._add(dt_s, *self._last_snapshot)
        self._last_time = now
        self._last_snapshot = (t, sp, heating)

    def _add(self, dt_s: float, t: float | None, sp: float | None, heating: bool) -> None:
        if not heating or t is None or sp is None:
            return
        dev = t - sp
        self.measured += dt_s
        self.dev_sum += dev * dt_s
        if abs(dev) <= TOLERANCE + 1e-9:
            self.inside += dt_s
        elif dev < 0:
            self.below += dt_s
            self.worst_below = dev if self.worst_below is None else min(self.worst_below, dev)
        else:
            self.above += dt_s
            self.worst_above = dev if self.worst_above is None else max(self.worst_above, dev)

    def rollover(self, now: datetime) -> dict[str, Any] | None:
        """Si la date a changé, clôture la journée et retourne son résumé."""
        today = dt_util.as_local(now).date()
        if self.day == today.isoformat():
            return None
        summary = {"date": self.day, **self.summary()}
        yesterday = (today - timedelta(days=1)).isoformat()
        self.yesterday = summary if self.day == yesterday else None
        self.day = today.isoformat()
        self._reset()
        return summary

    # ------------------------------------------------------------------ résultat
    def summary(self) -> dict[str, Any]:
        score = round(100 * self.inside / self.measured) if self.measured >= MIN_MEASURED_S else None
        return {
            "score": score,
            "temps_de_chauffage": duration_fr(self.measured),
            "dans_la_cible": duration_fr(self.inside),
            "sous_la_cible": duration_fr(self.below),
            "au_dessus_de_la_cible": duration_fr(self.above),
            "ecart_moyen": round(self.dev_sum / self.measured, 2) if self.measured else None,
            "pire_ecart_sous": round(self.worst_below, 1) if self.worst_below is not None else None,
            "pire_ecart_dessus": round(self.worst_above, 1) if self.worst_above is not None else None,
            "tolerance": f"±{TOLERANCE} °C".replace(".", ","),
        }
