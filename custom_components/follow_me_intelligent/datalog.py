"""Journal de données : une ligne CSV toutes les 5 minutes, un fichier par mois."""

from __future__ import annotations

import csv
import logging
import os
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util, slugify

from .const import DATA_DIR

_LOGGER = logging.getLogger(__name__)

BASE_COLUMNS = [
    "horodatage",
    "piece",
    "consigne",
    "mode",
    "envoye",
    "valeur_avant_arrondi",
    "biais",
    "terme_p",
    "terme_i",
    "terme_ext",
    "erreur_accumulee",
    "tendance_c_par_h",
    "exterieur",
    "etat",
    "regle",
    "correction",
    "evenements",
]


def data_dir(hass: HomeAssistant) -> str:
    return hass.config.path(DATA_DIR)


class DataLog:
    """Écrit le journal de données d'une tête."""

    def __init__(self, hass: HomeAssistant, title: str, extra_entities: list[str]) -> None:
        self.hass = hass
        self.slug = slugify(title)
        self.extra_entities = extra_entities
        self.columns = list(BASE_COLUMNS)
        for entity_id in extra_entities:
            self.columns.append(entity_id)
            if entity_id.startswith("climate."):
                # Pour une tête : son mode (état) + la température qu'elle affiche
                # (c'est la valeur Follow Me reçue) + sa consigne.
                self.columns.append(f"{entity_id}.current_temperature")
                self.columns.append(f"{entity_id}.temperature")
                self.columns.append(f"{entity_id}.fan_mode")
        self._current_path: str | None = None

    def _extra_values(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for entity_id in self.extra_entities:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                values[entity_id] = ""
                if entity_id.startswith("climate."):
                    for attr in ("current_temperature", "temperature", "fan_mode"):
                        values[f"{entity_id}.{attr}"] = ""
                continue
            values[entity_id] = state.state
            if entity_id.startswith("climate."):
                for attr in ("current_temperature", "temperature", "fan_mode"):
                    values[f"{entity_id}.{attr}"] = state.attributes.get(attr, "")
        return values

    @callback
    def async_write(self, row: dict[str, Any]) -> None:
        """Ajoute une ligne (écriture disque dans un fil séparé)."""
        full = {**row, **self._extra_values()}
        month = dt_util.now().strftime("%Y-%m")
        self.hass.async_add_executor_job(self._write, month, full)

    def _find_file(self, folder: str, month: str, header: str) -> str:
        """Fichier du mois avec les mêmes colonnes ; sinon un nouveau.

        Si on ajoute des capteurs en cours de mois, les colonnes changent : on
        commence un autre fichier (…_2.csv), et on le réutilise ensuite, même
        après un redémarrage.
        """
        if self._current_path and os.path.basename(self._current_path).startswith(
            f"{self.slug}_{month}"
        ) and os.path.exists(self._current_path):
            return self._current_path
        n = 1
        while True:
            name = f"{self.slug}_{month}.csv" if n == 1 else f"{self.slug}_{month}_{n}.csv"
            path = os.path.join(folder, name)
            if not os.path.exists(path):
                return path
            with open(path, encoding="utf-8-sig") as f:
                if f.readline().strip() == header:
                    return path
            n += 1

    def _write(self, month: str, row: dict[str, Any]) -> None:
        try:
            folder = data_dir(self.hass)
            os.makedirs(folder, exist_ok=True)
            header = ",".join(self.columns)
            path = self._find_file(folder, month, header)
            new = not os.path.exists(path)
            with open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self.columns, extrasaction="ignore")
                if new:
                    writer.writeheader()
                writer.writerow({k: _fmt(v) for k, v in row.items()})
            self._current_path = path
        except OSError as err:
            _LOGGER.warning("Journal de données : écriture impossible (%s)", err)


def _fmt(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, float):
        return round(value, 3)
    return value
