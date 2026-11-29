"""Téléchargement des données : zip + lien sécurisé dans une notification."""

from __future__ import annotations

from datetime import timedelta
import json
import os
import re
import zipfile

from aiohttp import web

from homeassistant.components import persistent_notification
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import KEY_HASS
from homeassistant.util import dt as dt_util, slugify

from .const import DOMAIN, EXPORT_KEEP, EXPORT_LINK_HOURS, EXPORT_SUBDIR, EXPORT_URL
from .datalog import data_dir

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.zip$")
_VIEW_KEY = f"{DOMAIN}_export_view"


def export_dir(hass: HomeAssistant) -> str:
    return os.path.join(data_dir(hass), EXPORT_SUBDIR)


class ExportView(HomeAssistantView):
    """Sert les fichiers zip (authentification requise, ou lien signé)."""

    url = EXPORT_URL
    name = f"api:{DOMAIN}:export"
    requires_auth = True

    async def get(self, request: web.Request, filename: str) -> web.StreamResponse:
        hass: HomeAssistant = request.app[KEY_HASS]
        if not _SAFE_NAME.match(filename):
            return web.Response(status=404)
        path = os.path.join(export_dir(hass), filename)
        if not os.path.isfile(path):
            return web.Response(status=404)
        return web.FileResponse(
            path,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


def async_register_view(hass: HomeAssistant) -> None:
    """Enregistre la vue une seule fois."""
    if hass.data.get(_VIEW_KEY):
        return
    hass.http.register_view(ExportView())
    hass.data[_VIEW_KEY] = True


def _build_zip(folder: str, out_dir: str, name: str, extras: dict[str, str]) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if os.path.isdir(folder):
            for fname in sorted(os.listdir(folder)):
                if fname.endswith(".csv"):
                    zf.write(os.path.join(folder, fname), arcname=f"donnees/{fname}")
        for arcname, content in extras.items():
            zf.writestr(arcname, content)
    # On ne garde que les derniers exports.
    zips = sorted(
        (f for f in os.listdir(out_dir) if f.endswith(".zip")),
        key=lambda f: os.path.getmtime(os.path.join(out_dir, f)),
    )
    for old in zips[:-EXPORT_KEEP]:
        try:
            os.remove(os.path.join(out_dir, old))
        except OSError:
            pass
    return path


async def async_export(hass: HomeAssistant) -> str:
    """Crée le zip (toutes les têtes) et publie une notification avec le lien."""
    stamp = dt_util.now().strftime("%Y%m%d_%H%M")
    name = f"follow_me_intelligent_{stamp}.zip"

    extras: dict[str, str] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        controller = getattr(entry, "runtime_data", None)
        slug = slugify(entry.title)
        settings = {
            "titre": entry.title,
            "donnees": dict(entry.data),
            "options": dict(entry.options),
        }
        if controller is not None:
            settings["etat_actuel"] = {
                "biais": controller.bias,
                "erreur_accumulee": controller.acc,
                "correction": controller.enabled,
                "regle": controller.rule,
                "diagnostic": controller.diag,
                "confort_hier": controller.comfort.yesterday,
                "confort_aujourd_hui": controller.comfort.summary(),
            }
            extras[f"journal_{slug}.txt"] = "\n".join(controller.journal_history)
        extras[f"reglages_{slug}.json"] = json.dumps(settings, ensure_ascii=False, indent=2, default=str)

    await hass.async_add_executor_job(
        _build_zip, data_dir(hass), export_dir(hass), name, extras
    )
    link = async_sign_path(
        hass,
        EXPORT_URL.format(filename=name),
        timedelta(hours=EXPORT_LINK_HOURS),
        use_content_user=True,
    )
    persistent_notification.async_create(
        hass,
        f'Les données sont prêtes : <a href="{link}" target="_blank"><b>Télécharger {name}</b></a>\n\n'
        "Si rien ne se passe, fais un clic droit sur le lien, puis « Ouvrir dans un nouvel onglet ».\n\n"
        f"Le lien est valide {EXPORT_LINK_HOURS} h. Le fichier contient les journaux de "
        "données de toutes les têtes, leurs réglages et les derniers événements.",
        title="Follow Me Intelligent",
        notification_id=f"{DOMAIN}_export",
    )
    return link
