# -*- coding: utf-8 -*-
# Python 3

import platform
import xbmc
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from resources.lib.config import cConfig
from resources.lib import tools
from resources.lib.logger import logger
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.handler.pluginHandler import cPluginHandler
from resources.lib import updateManager
from resources.lib.cache import cCache
from resources.lib.tools import infoDialog


def delHtmlCache():
    # Cache nach X Tagen löschen (ohne Notification - läuft im Hintergrund beim Start)
    deltaDay = int(cConfig().getSetting('cacheDeltaDay', 2))
    if deltaDay == 0:  # 0 = aus
        return
    deltaTime = 60 * 60 * 24 * deltaDay
    currentTime = int(time.time())
    if currentTime >= int(cConfig().getSetting('lastdelhtml', 0)) + deltaTime:
        # 'dummy': ein Handler ohne Gegenseite legt keine Cookie-Datei an (ohne das Wort entstand bei jedem
        # Aufraeumen eine leere Datei cookies/.txt)
        cRequestHandler('dummy').clearCache()
        cConfig().setSetting('lastdelhtml', str(currentTime))


def _resolverUpdate():
    """Resolver Update im Hintergrund - gibt Status zurück für Notification.

    Laeuft bei jedem Start; ob es etwas zu holen gibt, entscheidet updateManager am Commit von Gujals Master.
    """
    try:
        return updateManager.resolverUpdate()
    except Exception:
        import traceback
        logger.error('Resolver update error: %s' % traceback.format_exc())
        return False


def _lateResolverNotify(future):
    """Nachmeldung, wenn der Resolver-Check erst NACH dem 13s-Timeout fertig wird: gleiche Meldungslogik wie
    in main() — Erfolg still, Fehlschlag mit Ton, None bleibt stumm. Laeuft im Worker-Thread; futures
    garantiert genau EINEN Aufruf pro Future.
    """
    try:
        status = future.result()
    except Exception:
        status = False
    if status == True: infoDialog(cConfig().getLocalizedString(30116), sound=False, icon='INFO', time=6000)
    if status == False: infoDialog(cConfig().getLocalizedString(30117), sound=True, icon='ERROR')


# Nachpruefung der Seiten, die beim Start-Check nicht antworteten (RETRY_STATUSES): der Check nimmt sie aus der
# globalen Suche, ein Aussetzer beim Kodi-Start sieht aber genauso aus — EIN Versuch nach 2 Minuten, keine Schleife.
# Basistyp xbmc.Monitor (Kodi 22 haelt Klassen von Unterklassen fest); waitForAbort kehrt beim Beenden sofort zurueck.
RECHECK_DELAY = 120


def _recheckDomains():
    if xbmc.Monitor().waitForAbort(RECHECK_DELAY):
        return
    cPluginHandler().checkDomain(show_notify=False, retry=True)


def main():
    # Version und Python einmal je Start: beides braucht der Support zuerst.
    logger.info('[service]: xStream %s, Python %s' % (cConfig().getAddonInfo('version'), platform.python_version()))
    sFlag = cConfig().getAddonInfo('id') + '_main'
    cCache().set(sFlag, 'running')
    cConfig().setSetting(cConfig().getAddonInfo('id') + '_main', 'running')
    # Resolver Update und Domain Check parallel starten. BEWUSST OHNE `with`: beim Verlassen wartet
    # shutdown(wait=True) auf den Thread — der Timeout unten waere wirkungslos und der Kodi-Start koennte haengen.
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        try:
            resolver_future = executor.submit(_resolverUpdate)

            # Domain Check läuft gleichzeitig im Main Thread
            # show_notify=False: silent beim Auto-Check beim Kodi-Start (User hat nicht aktiv angefragt).
            # Manueller Button-Click in xstream.py behaelt den Notify (Default-Parameter).
            cPluginHandler().checkDomain(show_notify=False)

            # Html Cache aufraeumen BEVOR das Flag faellt: das Hauptmenue startet erst danach.
            delHtmlCache()
        finally:
            # Das Hauptmenue (xstream.py wartet auf das Flag) braucht Domain Check und Cache-Aufraeumen, nicht das
            # Resolver-Update: ResolveURL laedt erst am Hoster, bis dahin ist das Update meist durch.
            # Das Flag faellt IMMER, auch wenn ein Schritt abbricht — sonst wartet jedes Hauptmenue 16 s.
            cCache().set(sFlag, 'finished')

        # Ein abgelaufener Timeout ist KEIN Fehler — das Update laeuft weiter. 'skipped' haelt den Normalpfad
        # unten still, _lateResolverNotify meldet nach (Callback nur im Timeout-Fall, keine Doppelmeldung).
        try:
            resolver_status = resolver_future.result(timeout=13)
        except FutureTimeout:
            resolver_status = 'skipped'
            # Feuert genau einmal — auch wenn der Thread just in diesem
            # Moment fertig geworden ist (dann sofort, sonst bei Abschluss).
            resolver_future.add_done_callback(_lateResolverNotify)
        except Exception:
            resolver_status = False
    finally:
        # Nicht auf den Thread warten — er laeuft zu Ende oder wird mit Kodi beendet.
        executor.shutdown(wait=False)

    # Resolver Notification (nach Domain Check, damit sich Notifications nicht ueberschneiden); 'skipped' nur im
    # Timeout-Fall (oben). None ("kein Update verfuegbar") bleibt still; manualResolverUpdate() meldet auch None
    # (User hat aktiv geklickt).
    if resolver_status != 'skipped':
        if resolver_status == True: infoDialog(cConfig().getLocalizedString(30116), sound=False, icon='INFO', time=6000)
        if resolver_status == False: infoDialog(cConfig().getLocalizedString(30117), sound=True, icon='ERROR')

    # Zuletzt, weil der Service hierfuer zwei Minuten wach bleibt (Begruendung oben).
    _recheckDomains()


if __name__ == "__main__":
    main()
