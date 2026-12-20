# -*- coding: utf-8 -*-
# Python 3

import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qsl

import certifi
import xbmc
from resources.lib.gui.gui import cGui
from resources.lib.config import cConfig
from resources.lib.logger import logger

# Dateiendungen, bei denen die Adresse sicher kein HLS ist: dort entfaellt die
# Inhaltspruefung, der native Player spielt die Datei.
_NO_HLS_EXTENSIONS = ('.mp4', '.mkv', '.avi', '.webm', '.mov', '.flv')
# Dateiendungen, unter denen Hoster ihre Playlists fuehren: dort ist es HLS, die Inhaltspruefung entfaellt —
# scheiterte sie an einer langsamen Antwort, laese Kodis Demuxer die Playlist als Textvideo, das sofort endet
# (der Auto-Modus bliebe stehen).
_HLS_EXTENSIONS = ('.txt',)


# Kodi-Optionen in der Pipe hinter der Adresse (CurlFile), keine Kopfzeilen: der Player
# nimmt sie fuer sich, der Vorabruf laesst sie weg; alles andere geht als Kopfzeile mit.
_PIPE_OPTIONS = ('verifypeer', 'seekable', 'connection-timeout', 'failonerror', 'redirect-limit', 'encoding',
                 'acceptencoding', 'noshout', 'accept-charset', 'sslcipherlist', 'postdata', 'active-remote',
                 'ipversion', 'auth')
_sslContexts = {}


def _sslContext():
    """TLS-Kontext des Vorabrufs, einmal je Prozess: Zertifikatspruefung mit den Zertifikaten aus
    certifi wie beim requestHandler — derselbe Speicher auf jeder Plattform, unabhaengig davon,
    was Kodi dem Python mitgibt."""
    oContext = _sslContexts.get('certifi')
    if oContext is None:
        oContext = ssl.create_default_context(cafile=certifi.where())
        _sslContexts['certifi'] = oContext
    return oContext


class _Redirect308(urllib.request.HTTPRedirectHandler):
    # 308 folgen wie 301, 302, 303 und 307: urllib kennt den Code erst ab Python 3.11, Kodi 21 bringt unter
    # Windows und Xbox Python 3.8 mit (Kodi-Quelle 21.3, Paketliste fuer Windows) — dort las der Vorabruf hinter
    # einer 308 nichts. Dieselbe Regel wie im requestHandler (RedirectFilter): 308 geht als 307 an die Stdlib.
    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, 307 if code == 308 else code,
                                                                   msg, headers, newurl)


def _probe(url, headerString):
    """Ein Abruf der Adresse: Header der Pipe, nur der Anfang (1 KB), Frist = Einstellung „Timeout fuer Anfragen".
    Antwortet = Inhalt in der Frist oder ein 4xx; Zeitablauf, keine Verbindung oder 5xx = keine Antwort (Kodi 22
    fragt sonst selbst im Oberflaechen-Thread und haengt bei einem Stopp). Rueckgabe (antwortet, Anfang, Vermerk).
    """
    if not url.lower().startswith(('http://', 'https://')):
        return True, b'', 'nur bei http'
    headers = {k: v for k, v in parse_qsl(headerString) if k.lower() not in _PIPE_OPTIONS} if headerString else {}
    if not any(key.lower() == 'user-agent' for key in headers):
        # Ohne User-Agent in der Pipe ruft Kodi mit seinem eigenen ab; der Abruf fragt mit demselben, damit
        # der Server beide gleich behandelt.
        headers['User-Agent'] = xbmc.getUserAgent()
    start = time.time()
    try:
        request = urllib.request.Request(url, headers=headers)
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_sslContext()), _Redirect308())
        with opener.open(request, timeout=int(cConfig().getSetting('requestTimeout', 10))) as response:
            head = response.read(1024)
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            return False, b'', 'HTTP %d nach %.2f s' % (e.code, time.time() - start)
        return True, b'', 'HTTP %d' % e.code
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLError):
            # Der Server hat geantwortet, nur die TLS-Verhandlung scheitert: das entscheidet der Player (Kodi prueft
            # selbst, ausser die Pipe traegt verifypeer=false) — der Vorabruf darf nicht strenger sein als der Player.
            return True, b'', 'TLS %s' % type(e.reason).__name__
        return False, b'', '%s nach %.2f s' % (type(e.reason).__name__, time.time() - start)
    except Exception as e:
        return False, b'', '%s nach %.2f s' % (type(e).__name__, time.time() - start)
    return True, head, '%.2f s' % (time.time() - start)


def _isHls(head):
    # HLS am Inhalt erkennen: eine Playlist beginnt mit #EXTM3U (Hoster liefern Playlists auch als text/plain).
    return head.lstrip(b'\xef\xbb\xbf \r\n\t').startswith(b'#EXTM3U')


def probeStream(link):
    """Vorab-Abruf vor einer Hoster-Wiedergabe (wie bei Live-TV): antwortet die Adresse nicht (_probe), startet der
    Player gar nicht — der Aufrufer meldet es, im Auto-Modus kommt der naechste Hoster. Rueckgabe (antwortet, Anfang
    fuer applyIsa).
    """
    url, _sep, headerString = link.partition('|')
    bAnswered, head, how = _probe(url, headerString)
    if bAnswered:
        logger.info('-> [player]: Vorabruf %s: %s' % (how, url))
    else:
        logger.error('-> [player]: Adresse antwortet nicht (%s), kein Start: %s' % (how, url))
    return bAnswered, head


def applyIsa(list_item, link, head=None):
    # HLS laeuft ueber InputStream Adaptive, sobald es installiert und aktiv ist, sonst nativ: Kodis Demuxer weist
    # Playlists und Segmente mit fremder Endung ab (.js, .txt, .woff2 — getarnte Hoster), ISA liest sie. Rueckgabe:
    # Adresse fuer play() und ob ISA greift; head = Anfang aus probeStream, ohne ihn prueft der Helfer selbst.
    url, _sep, headerString = link.partition('|')
    if not xbmc.getCondVisibility('System.AddonIsEnabled(inputstream.adaptive)'):
        logger.info('-> [player]: ISA nicht aktiv, Wiedergabe nativ: %s' % url)
        return link, False
    if '.m3u8' in link or url.lower().split('?')[0].endswith(_HLS_EXTENSIONS):
        isHls, how = True, 'Endung'
    elif url.lower().split('?')[0].endswith(_NO_HLS_EXTENSIONS):
        isHls, how = False, 'Endung'
    elif head is not None:
        isHls, how = _isHls(head), 'Inhalt'
    else:
        bAnswered, head, how = _probe(url, headerString)
        isHls, how = (_isHls(head), 'Inhalt, ' + how) if bAnswered else (False, 'Pruefung ' + how)
    if not isHls:
        logger.info('-> [player]: kein HLS (%s), Wiedergabe nativ: %s' % (how, url))
        return link, False
    # Pfad ohne Pipe: neuere ISA schneidet sie selbst ab, aeltere setzt die Header nur fuer den ersten
    # Playlist-Abruf (Child-Playlist und Segmente bekaemen sie nicht).
    list_item.setPath(url)
    list_item.setProperty('inputstream', 'inputstream.adaptive')
    if headerString:
        # Kodi reicht an ISA nur Properties durch, die ISA anmeldet, und jede Generation kennt andere: manifest/
        # stream_headers (Playlists, Segmente), common_headers (nur neuere ISA, auch AES-Schluessel), license_key
        # "|Header" (aeltere ISA holt den Schluessel mit diesen Headern; ohne license_type keine DRM-Sitzung).
        list_item.setProperty('inputstream.adaptive.manifest_headers', headerString)
        list_item.setProperty('inputstream.adaptive.stream_headers', headerString)
        list_item.setProperty('inputstream.adaptive.common_headers', headerString)
        list_item.setProperty('inputstream.adaptive.license_key', '|' + headerString)
    list_item.setMimeType('application/vnd.apple.mpegurl')
    list_item.setContentLookup(False)
    logger.info('-> [player]: HLS (%s), Wiedergabe ueber ISA: %s' % (how, url))
    return url, True


class XstreamPlayer(xbmc.Player):
    # Ein Exemplar je Abspielversuch. Als Erfolg zaehlt nur onAVStarted: onPlayBackStarted meldet Kodi schon
    # beim Oeffnen der Datei; ein Fehlstart endet mit onPlayBackStopped oder onPlayBackEnded, jeweils ohne
    # onAVStarted davor.
    def __init__(self, *args, **kwargs):
        xbmc.Player.__init__(self, *args, **kwargs)
        self.streamFinished = False
        self.avStarted = False

    def onPlayBackStarted(self):
        logger.info('starting Playback')

    def onAVStarted(self):
        if self.streamFinished:
            return
        logger.info('AV started')
        self.avStarted = True

    def onPlayBackStopped(self):
        self._finish('Playback stopped')

    def onPlayBackEnded(self):
        self._finish('Playback completed')

    def onPlayBackError(self):
        # Einen Fehlstart meldet Kodi an Python als onPlayBackStopped; dieser Rueckruf kommt derzeit
        # nicht an und bleibt als Absicherung.
        self._finish('Playback error')

    def _finish(self, message):
        # Ist dieser Versuch schon beendet, gehoeren weitere Meldungen zu einer
        # spaeteren Wiedergabe (die Exemplare leben bis zum Skriptende, siehe
        # cPlayer._players) und werden hier nicht mehr gewertet.
        if self.streamFinished:
            return
        logger.info(message)
        if not self.avStarted:
            logger.error('Kodi failed to open stream')
        self.streamFinished = True



class cPlayer:
    # Alle Player-Exemplare eines Skriptlaufs bleiben bis zum Skriptende erhalten: Kodis neue SWIG-Anbindung gibt
    # beim Freigeben einer xbmc.Player-Unterklasse die Klasse nicht frei (Speicher waechst je Wiedergabe).
    # Dasselbe Muster: _TrailerPlayer (trailer.py) und WindowsBoxes (tmdb/info.py).
    _players = []

    def startPlayer(self, isa=False, untilAv=False):
        # isa: der Versuch laeuft ueber InputStream Adaptive, dessen Fehlerfenster wird geschlossen (unten).
        # untilAv: nur bis zum ersten Bild warten (Live-TV, sonst bliebe das Skript bis zum Stopp offen).
        # Rueckgabe in beiden Faellen avStarted.
        logger.info('start player')
        xbmcPlayer = XstreamPlayer()
        cPlayer._players.append(xbmcPlayer)
        monitor = xbmc.Monitor()
        while (not monitor.abortRequested()) and (not xbmcPlayer.streamFinished) \
                and not (untilAv and xbmcPlayer.avStarted):
            # Die Rueckrufe laufen waehrend waitForAbort; ein kurzer Takt haelt die Wartezeit bis zum
            # naechsten Hoster klein und kostet waehrend der Wiedergabe nichts Messbares.
            monitor.waitForAbort(0.25)
            # Neuere ISA zeigt bei fehlender oder leerer Playlist ein eigenes OK-Fenster, das das Oeffnen haelt: es
            # wird geschlossen, solange der Player oeffnet und noch kein Bild da ist. Die Beschriftung wird nicht
            # gelesen (ein frisches Fenster traegt noch die alte); Kodis eigenes Fenster nach dem Stopp bleibt.
            if isa and not xbmcPlayer.avStarted and not xbmcPlayer.streamFinished \
                    and xbmc.getCondVisibility('Window.IsActive(okdialog)') and xbmcPlayer.isPlaying():
                xbmc.executebuiltin('Dialog.Close(okdialog,true)')
        return xbmcPlayer.avStarted