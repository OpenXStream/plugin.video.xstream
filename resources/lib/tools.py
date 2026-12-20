# -*- coding: utf-8 -*-
# Python 3

import xbmc
import xbmcgui
import hashlib
import re
import os
import threading

from xbmcvfs import translatePath
from resources.lib.config import cConfig
from urllib.parse import quote, unquote, quote_plus, unquote_plus, urlparse
from html.entities import name2codepoint
from difflib import SequenceMatcher
from functools import lru_cache
from os import path, chdir

def platform():
    # Name und Version des Betriebssystems, wie Kodi sie selbst ermittelt (Kodi-Quelle SystemInfo.cpp). Die Support-Info
    # fragt sie zuerst und startet damit Kodis Hintergrund-Job, darum laenger gewartet; bleibt er beschaeftigt: Unbekannt.
    sInfo = _sysInfo('System.OSVersionInfo', 100)
    if not sInfo or sInfo == xbmc.getLocalizedString(503):
        return cConfig().getLocalizedString(30925)  # Unbekannt
    return sInfo


# Info Meldung im Kodi
def infoDialog(message, heading=cConfig().getAddonInfo('name'), icon='', time=5000, sound=False):
    if icon == '': icon = cConfig().getAddonInfo('icon')
    elif icon == 'INFO': icon = xbmcgui.NOTIFICATION_INFO
    elif icon == 'WARNING': icon = xbmcgui.NOTIFICATION_WARNING
    elif icon == 'ERROR': icon = xbmcgui.NOTIFICATION_ERROR
    xbmcgui.Dialog().notification(heading, message, icon, time, sound=sound)


# Lehnt ein Dienst den EIGENEN Schluessel ab (TMDB, 2Captcha), kommt bei beiden dieselbe Einblendung (Ueberschrift
# der Dienst, Text der Grund) — hoechstens einmal je Dienst und Grund in einem Plugin-Aufruf (sonst je TMDB-Abfrage
# einer Liste eine); der Lock serialisiert gleichzeitige Meldungen.
_keyRejectedShown = set()
_keyRejectedLock = threading.Lock()


def keyRejected(sService, iReason):
    with _keyRejectedLock:
        if (sService, iReason) in _keyRejectedShown:
            return
        _keyRejectedShown.add((sService, iReason))
    infoDialog(cConfig().getLocalizedString(iReason), heading=sService, icon='ERROR', time=10000)


def keySwitch(sKey, aSettings=(), sMarker=''):
    """Ohne Schluessel aus (BurningSeries: 2Captcha, TMDB-Browser: TMDB; ob er gilt, sagt erst der Dienst, keyRejected).
    sMarker merkt, was HIER abgeschaltet wurde ('neu' = noch nie gelaufen), nur das kommt mit Schluessel wieder an.
    Ohne aSettings (TMDB-Browser) entscheidet die Rueckgabe: (Schluessel da, wieder eingeschaltete Einstellungen)."""
    if not aSettings:
        return bool(sKey), []
    sOff = cConfig().getSetting(sMarker)
    if sOff == 'neu':
        aOff = [] if sKey else list(aSettings)
    else:
        aOff = [s for s in sOff.split(',') if s in aSettings]
    if not sKey:
        aNew = [s for s in aSettings if cConfig().getSetting(s) != 'false']
        for s in aNew:
            cConfig().setSetting(s, 'false')
        sNew = ','.join(s for s in aSettings if s in aOff or s in aNew)
        if sNew != sOff:
            cConfig().setSetting(sMarker, sNew)
        return False, []
    for s in aOff:
        cConfig().setSetting(s, 'true')
    if sOff:
        cConfig().setSetting(sMarker, '')
    return True, aOff


class cParser:
    @staticmethod
    def _get_compiled_pattern(pattern, flags=0):
        return re.compile(pattern, flags)
    
    @staticmethod
    def _replaceSpecialCharacters(s):
        try:
            # Umlaute Unicode konvertieren
            for t in (('\\/', '/'), ('&amp;', '&'), ('\\u00c4', 'Ä'), ('\\u00e4', 'ä'),
                ('\\u00d6', 'Ö'), ('\\u00f6', 'ö'), ('\\u00dc', 'Ü'), ('\\u00fc', 'ü'),
                ('\\u00df', 'ß'), ('\\u2013', '-'), ('\\u00b2', '²'), ('\\u00b3', '³'),
                ('\\u00e9', 'é'), ('\\u2018', '‘'), ('\\u201e', '„'), ('\\u201c', '“'),
                ('\\u00c9', 'É'), ('\\u2026', '...'), ('\\u202f', 'h'), ('\\u2019', '’'),
                ('\\u0308', '̈'), ('\\u00e8', 'è'), ('#038;', ''), ('\\u00f8', 'ø'),
                ('／', '/'), ('\\u00e1', 'á'), ('&#8211;', '-'), ('&#8220;', '“'), ('&#8222;', '„'),
                ('&#8217;', '’'), ('&#8230;', '…'), ('\\u00bc', '¼'), ('\\u00bd', '½'), ('\\u00be', '¾'),
                ('\\u2153', '⅓'), ('\\u002A', '*')):
                s = s.replace(*t)

            # Umlaute HTML konvertieren
            for h in (('\\/', '/'), ('&#x26;', '&'), ('&#039;', "'"), ("&#39;", "'"),
                ('&#xC4;', 'Ä'), ('&#xE4;', 'ä'), ('&#xD6;', 'Ö'), ('&#xF6;', 'ö'),
                ('&#xDC;', 'Ü'), ('&#xFC;', 'ü'), ('&#xDF;', 'ß') , ('&#xB2;', '²'),
                ('&#xB3;', '³'), ('&#xBC;', '¼'), ('&#xBD;', '½'), ('&#xBE;', '¾'),
                ('&#8531;', '⅓'), ('&#8727;', '*')):
                s = s.replace(*h)
        except:
            pass
        return s

    @staticmethod
    def parseSingleResult(sHtmlContent, pattern):
        if sHtmlContent:
            flags = re.S | re.M

            matches = cParser._get_compiled_pattern(pattern, flags).search(sHtmlContent)
            
            if matches:
                if matches.lastindex is not None and matches.lastindex >= 1:
                    return True, cParser._replaceSpecialCharacters(matches.group(1))
                else:
                    # fallback to the entire match if no group was captured
                    return True, cParser._replaceSpecialCharacters(matches.group(0))
        return False, None
    
    @staticmethod
    def parse(sHtmlContent, pattern, iMinFoundValue=1):
        if sHtmlContent:
            flags = re.DOTALL

            aMatches = cParser._get_compiled_pattern(pattern, flags).findall(sHtmlContent)
            
            if len(aMatches) >= iMinFoundValue:
                if isinstance(aMatches[0], tuple):
                    aMatches = [tuple(cParser._replaceSpecialCharacters(x) if isinstance(x, str) and x is not None else '' for x in match) for match in aMatches]
                else:
                    aMatches = [cParser._replaceSpecialCharacters(x) if isinstance(x, str) and x is not None else '' for x in aMatches]
                
                return True, aMatches
        return False, None

    @staticmethod
    def search(pattern, sValue):
        return cParser._get_compiled_pattern(pattern, re.IGNORECASE).search(sValue)

    @staticmethod
    def escape(sValue):
        return re.escape(sValue)

    @staticmethod
    def normalizeTitle(sTitle):
        """Titel fuer den Suchvergleich angleichen — EINE Wahrheit fuer alle Filter: Kleinschreibung; Punkte,
        Apostrophe und Sternchen fallen weg (S.W.A.T. -> swat), andere Nicht-Wortzeichen werden ein Leerzeichen
        (Spider-Man -> spider man), Umlaute und ß umgeschrieben (König -> koenig). Angezeigt wird der Originaltitel.
        """
        sTitle = str(sTitle).lower()
        for sUmlaut, sUmschrift in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss')):
            sTitle = sTitle.replace(sUmlaut, sUmschrift)
        # auch der linke typografische Apostroph zaehlt als Apostroph („geht\u2018s" wie „geht's")
        sTitle = re.sub(r"[.'\u2018\u2019*`\u00b4]", '', sTitle)
        sTitle = re.sub(r'[^\w]+', ' ', sTitle)
        return re.sub(r'\s+', ' ', sTitle).strip()

    # Suchtitel: Zusaetze der Seiten, die nicht zum Titel gehoeren — EINE Wahrheit fuer Weitere Quellen
    # (xstream.searchAlter) und die TMDB-Namenssuche; mit Zusatz fanden andere Seiten und TMDB nichts oder das Falsche.
    # Angezeigt wird immer der Originaltitel. Alternativname hinter „ | " (burningseries): der erste Name bleibt.
    _RE_ALT_TITLE = re.compile(r'\s+\|\s+.*$')
    # Seiten-Anmerkung in Sternchen am Titelende: *Subbed*, *ENGLISH*, *2025*, *Gute Qualitaet*
    # (hdfilme, filmpalast). Nur mit Leerzeichen davor — „M*A*S*H" und „Thunderbolts*" bleiben.
    _RE_STAR_NOTE = re.compile(r'\s+\*[^*]{1,40}\*\s*$')
    # Sprach-Zusatz am Titelende: zwei Sprachpaare hintereinander („Jap Dub Ger Sub", animetoast), eine Klammer mit
    # hoechstens einem Wort vor Dub/Sub („(Subbed)"), „(OmU)", Ger/German + Dub/Sub mit oder ohne Klammer („[GerSub]").
    # Ein nacktes Dub/Sub ohne Ger bleibt („Duckman … Das Sub" ist ein Folgentitel).
    _RE_LANG_NOTE = re.compile(r'(?:\s+[A-Z][a-z]{0,2}[\s-]+(?:Dub|Sub)(?:bed)?){2,}\s*$'
                               r'|\s*[\(\[]\s*(?:[^\W\d_]+[\s-]+)?(?:Dub|Sub)(?:bed)?\s*[\)\]]\s*$'
                               r'|\s*\(\s*OmU\s*\)\s*$'
                               r'|\s*[\(\[\*]?\bGer(?:man)?[\s-]*(?:Dub|Sub)(?:bed)?\b[\)\]\*]?\s*$', re.I)
    # Kuerzel-Klammer am Titelende aus 2-3 Grossbuchstaben, rund oder eckig: Land oder Format —
    # (US), (UK), (AUS), (ROK), (TV), (ONA), [OVA]. Gross/klein zaehlt: „(Un)Well" oder „(noch)" bleiben.
    _RE_CODE_NOTE = re.compile(r'\s*[\(\[][A-Z]{2,3}[\)\]]\s*$')
    # Typ-Angabe in Klammern am Titelende: (Zeichentrick), (Anime), (Live Action), (Serie),
    # (Realserie), (Filmreihe), (J-Drama)/(K-Drama) — 13 Titel bei burningseries, serienstream, einschalten.
    _RE_TYPE_NOTE = re.compile(r'\s*\(\s*(?:Zeichentrick|Anime|Live\s+Action|Serie|Realserie|Filmreihe|[A-Z]-Drama)\s*\)\s*$', re.I)
    # Staffel-/Folgen-Angabe der Seite in einer Klammer am Titelende („(nur aktuelle/verfuegbare Staffel/Folgen)",
    # „(Seasons 1 - 16)", „[2016 zw. s03/s04]") — mit dem Zusatz finden TMDB und die anderen Seiten nichts. Eine
    # Klammer ohne diese Woerter bleibt („(Live in 3D)", „(500) Days of Summer").
    _RE_SEASON_NOTE = re.compile(r'\s*[\(\[][^\(\)\[\]]*\b(?:Staffeln?|Folgen?|Seasons?|s\d{2})\b[^\(\)\[\]]*[\)\]]\s*$', re.I)
    # Jahr in Klammern am Titelende („Black Box *Subbed* (2026)", „Baki Ger Dub (2018)"): die
    # Ende-Regeln sehen sonst keinen Zusatz, weil das Jahr dahinter steht. Weitere Quellen
    # schneidet das Jahr vor dem Aufruf, die TMDB-Suche erst danach — deshalb hier abnehmen.
    _RE_YEAR_TAIL = re.compile(r'\s*\((?:19|20)\d{2}\)\s*$')
    # Fassungs-Angabe in Klammern an beliebiger Stelle: die Klammer fliegt, sobald sie eines dieser zehn Woerter
    # enthaelt („(Directors Cut/Remastered)", „[Uncut]"); „(Version 2)" und Titel ohne Klammer („Final Cut") bleiben.
    # Eine strenge Wortliste je Klammer fand weniger und verpasste benannte Schnitte — nicht darauf zurueckbauen.
    _EDITION_WORDS = r'\b(?:uncut|unrated|extended|remastered|uncensored|theatrical|colorized|langfassung|cut|edition)\b'
    _RE_EDITION_NOTE = re.compile(r'\s*(?:\((?=[^()]*' + _EDITION_WORDS + r')[^()]{2,60}\)'
                                  r'|\[(?=[^\[\]]*' + _EDITION_WORDS + r')[^\[\]]{2,60}\])', re.I)

    @staticmethod
    def stripTitleNotes(sTitle):
        """Zusaetze der Seite aus einem SUCHtitel entfernen (Regeln oben), mehrere am Ende nacheinander. Ohne Treffer
        kommt der Titel zeichengleich zurueck. Ein Jahr in Klammern hinter dem Zusatz wird fuer die Ende-Regeln
        abgenommen und faellt mit; ein Jahr ohne Zusatz davor bleibt stehen.
        """
        sBody = cParser._RE_YEAR_TAIL.sub('', sTitle) if cParser._RE_YEAR_TAIL.search(sTitle) else sTitle
        sNew = cParser._RE_ALT_TITLE.sub('', sBody)
        for _ in range(3):
            sPrev = sNew
            for oRe in (cParser._RE_STAR_NOTE, cParser._RE_LANG_NOTE, cParser._RE_CODE_NOTE, cParser._RE_TYPE_NOTE, cParser._RE_SEASON_NOTE):
                sNew = oRe.sub('', sNew)
            if sNew == sPrev:
                break
        sNew = cParser._RE_EDITION_NOTE.sub('', sNew)
        if sNew == sBody:
            return sTitle
        # Besteht der Titel NUR aus einer Zusatz-Form, ist sie der Titel („[REC] (2007)", sonst ein leerer Suchtitel)
        if not sNew.strip():
            return sTitle
        # ein durch den Schnitt verwaister Doppelpunkt faellt mit („Digimon Adventure: Ger Sub")
        return sNew.strip().rstrip(':').strip()

    # Englische Staffelformen („Season 2", „2nd Season", „Final Season", „Part 2") und die S01E02-Form: Nummernpflicht
    # ausser bei „Final Season" („Season of the Witch" bleibt); „Part N" trifft auch Filmreihen — gewollt. Nicht mitten
    # in einer Klammer schneiden, einen uebrig bleibenden Doppelpunkt abwerfen („Attack on Titan: Final Season").
    _RE_SEASON_FORM = re.compile(r'^(.+?)\s*-?\s+(?:Season\s*\d+|\d+(?:st|nd|rd|th)\s+Season|Final\s+Season|Part\s*\d+)\b.*$', re.I)
    # Staffel UND Folge mit Nummer („S01 E01", „S1 F7", „S01E03") — die Token in stripSeasonForms kennen nur
    # Staffeln mit fuehrender Null
    _RE_SEASON_EPISODE = re.compile(r'\s+S\d{1,3}\s*[EF]\d{1,4}\b.*$')

    @staticmethod
    def stripSeasonForms(sTitle):
        """Englische Staffelformen und die S01E02-Form aus einem SUCHtitel schneiden — fuer Weitere Quellen und die
        TMDB-Seriensuche gleich.
        """
        sNew = sTitle
        # Folgenkennung der Neue-Episoden-Listen („Dragon Ball Daima (S01E20) [DE]", serienstream) samt Rest
        sNew = re.sub(r'\s*\(S\d+E\d+\).*$', '', sNew)
        sCut = cParser._RE_SEASON_FORM.sub(r'\1', sNew).strip().rstrip(':').strip()
        if sCut and sCut.count('(') == sCut.count(')'):
            sNew = sCut
        sCut = cParser._RE_SEASON_EPISODE.sub('', sNew)
        if sCut == sNew:
            # nackte Staffel oder Folge („Doctor Who S03", „Hogan Family S01-S06", „Serie E05")
            for token in (' S0', ' E0'):
                if token in sNew:
                    sCut = sNew.split(token)[0]
                    break
        if sCut != sNew:
            # nur hier den Trenner mitnehmen („Name - S01E01 - Folge" → „Name"), auch den Gedankenstrich
            # („Ip Man – Die Serie – S01 E10"); ein allgemeines rstrip('-') traefe Titel wie „GAMERA -Rebirth-"
            sNew = sCut.strip().rstrip('-–—:').strip()
        return sNew if sNew != sTitle else sTitle

    # Platzhalter-Titel der Seiten mit der Nummer der Folge: „Folge 5", „Episode 5", hdfilmes „Episoden 5"
    _RE_EPISODE_PLACEHOLDER = re.compile(r'^(?:folge|episoden?)\s*0*(\d+)$', re.I)

    @staticmethod
    def episodeLabel(season, episode, title='', fallback=None, altTitle=''):
        """Label eines Folgen-Eintrags, EINE Form auf allen Sites: „S01E05 - Titel", ohne Titel „S01E05". Ein
        Platzhalter mit derselben Nummer („Folge 5") faellt weg, dann springt `altTitle` ein; Staffel 0 wird S00.
        Ohne ganze Zahlen wird nichts geraten: `fallback` (die eigene Form der Site), sonst „Folge N - Titel".
        """
        try:
            iEpisode = int(str(episode).strip())
        except ValueError:
            iEpisode = None

        def _echt(sWert):
            # der Titel ohne den Platzhalter der eigenen Nummer
            sWert = str(sWert or '').strip()
            m = cParser._RE_EPISODE_PLACEHOLDER.match(sWert)
            return '' if m and int(m.group(1)) == iEpisode else sWert
        sTitle = _echt(title) or _echt(altTitle)
        try:
            iSeason = int(str(season).strip())
        except ValueError:
            iSeason = None
        if iSeason is not None and iEpisode is not None and iSeason >= 0 and iEpisode >= 0:
            sLabel = 'S%02dE%02d' % (iSeason, iEpisode)
        elif fallback is not None:
            return fallback
        else:
            sLabel = '%s %s' % (cConfig().getLocalizedString(30513), iEpisode if iEpisode is not None else str(episode).strip())
        return '%s - %s' % (sLabel, sTitle) if sTitle else sLabel

    @staticmethod
    def searchTitle(sSearchText, sTitle):
        """Titelfilter der Suchen: steht der Suchbegriff im Titel, beide normalisiert? Eine Obermenge des strikten
        Vergleichs (nur Interpunktion faellt weg); ein leerer Suchbegriff filtert nicht.
        """
        sNeedle = cParser.normalizeTitle(sSearchText)
        if not sNeedle:
            return True
        return sNeedle in cParser.normalizeTitle(sTitle)

    @staticmethod
    def getNumberFromString(sValue):
        aMatches = re.compile(r'\d+').findall(sValue)
        if len(aMatches) > 0:
            return int(aMatches[0])
        return 0

    @staticmethod
    def urlparse(sUrl):
        return urlparse(sUrl.replace('www.', '')).netloc.title()

    @staticmethod
    def urlDecode(sUrl):
        return unquote(sUrl)

    @staticmethod
    def urlEncode(sUrl, safe=''):
        return quote(sUrl, safe)

    @staticmethod
    def quote(sUrl):
        return quote(sUrl)

    @staticmethod
    def plainApostrophe(sText):
        """Suchbegriff: die typografischen Apostrophe \u2018 und \u2019 durch den geraden ersetzen. Kodis Tastatur
        schreibt den geraden, der typografische kommt mit einem Titel aus einer Liste oder vom Handy — viele Seiten
        finden mit ihm ihre Titel nicht. Fragt eine Seite zeichengenau und fuehrt beide Formen: apostropheForms.
        """
        return str(sText).replace('\u2018', "'").replace('\u2019', "'")

    @staticmethod
    def apostropheForms(sSearchText):
        """Die Formen fuer eine Seite, deren Suche den Apostroph zeichengenau nimmt und deren Titel beide Formen
        tragen: erst der Begriff mit dem geraden Apostroph, dann mit dem typografischen; ohne Apostroph nur der Begriff.
        """
        sPlain = cParser.plainApostrophe(sSearchText)
        if "'" not in sPlain:
            return [sPlain]
        return [sPlain, sPlain.replace("'", '\u2019')]

    @staticmethod
    def quotePlus(sUrl):
        return quote_plus(sUrl)


class cUtil:
    @staticmethod
    def removeHtmlTags(sValue, sReplace=''):
        return re.compile(r'<.*?>').sub(sReplace, sValue)

    @staticmethod
    def unescape(text):
        def fixup(m):
            text = m.group(0)
            if not text.endswith(';'): text += ';'
            if text[:2] == '&#':
                # Eine Zahl ausserhalb des Unicode-Bereichs bleibt als Text stehen: chr() wirft dafuer
                # ValueError, bei einer sehr grossen Zahl bis Python 3.12 OverflowError (sonst Skriptfehler)
                try:
                    if text[:3].lower() == '&#x':
                        return chr(int(text[3:-1], 16))
                    else:
                        return chr(int(text[2:-1]))
                except (ValueError, OverflowError):
                    pass
            else:
                try:
                    text = chr(name2codepoint[text[1:-1]])
                except KeyError:
                    pass
            return text

        if isinstance(text, str):
            try:
                text = text.decode('utf-8')
            except Exception:
                try:
                    text = text.decode('utf-8', 'ignore')
                except Exception:
                    pass
        # Hex-Verweise mit ihren Buchstaben (&#xC4;), nicht nur Ziffern hinter dem x
        return re.compile('&(\\w+;|#[xX][0-9a-fA-F]+;?|#\\d+;?)').sub(fixup, text.strip())

    @staticmethod
    def cleanse_text(text):
        if text is None: text = ''
        text = cUtil.removeHtmlTags(text)
        return text

    # Marken, die eine Seite kodiert liefert (&lt;br&gt;) und die erst nach dem Aufloesen als Marke dastehen
    _RE_DESC_TAGS = re.compile(r'</?(?:br|p|b|i|u|em|strong|span|div|a|li|ul|ol)(?:\s+[a-z-]+\s*=[^<>]{0,300})?\s*/?>', re.I)

    @staticmethod
    def cleanse_description(text):
        # Beschreibung fuer die Anzeige: Marken weg, Zeichenverweise aufgeloest, auch mehrfach kodierte
        # (&amp;amp;quot;). Danach nur die bekannten Marken streichen, kein beliebiges <…>: ein aufgeloestes
        # „<" oder „>" ist Text. Nur fuer die Beschreibung — am Titel haengen Gesehen-Status und Favoriten.
        text = cUtil.cleanse_text(text)
        for _ in range(8):
            if '&' not in text:
                break
            sNeu = cUtil.unescape(text)
            if sNeu == text:
                break
            text = sNeu
        return cUtil._RE_DESC_TAGS.sub('', text)

    @staticmethod
    @lru_cache(maxsize=200000)
    def get_seq_match_ratio(token1, token2):
        return SequenceMatcher(None, token1, token2).ratio()
    
    @staticmethod
    def isSimilarByToken(sSearch, sText, threshold=0.9):
        tokens_sSearch = sSearch.split()
        tokens_sText = sText.split()

        if not tokens_sSearch:
            return False

        best_ratios = [
            max(cUtil.get_seq_match_ratio(token, token2) for token2 in tokens_sText)
            for token in tokens_sSearch
        ]
        return (sum(best_ratios) / len(best_ratios)) >= threshold

def _sysInfo(sLabel, iLesungen):
    # Netzwerk und Betriebssystem holt Kodi in einem Hintergrund-Job und antwortet bis dahin mit seinem Text 503
    # („Beschäftigt" in der Sprache der Oberflaeche, Kodi-Quelle InfoLoader.cpp) — gewartet wird auf diesen Text.
    sBusy = xbmc.getLocalizedString(503)
    status = xbmc.getInfoLabel(sLabel)
    loop = 1
    while sBusy and status == sBusy and loop < iLesungen:
        xbmc.sleep(20)
        status = xbmc.getInfoLabel(sLabel)
        loop += 1
    return status


def getDNS(dns):
    return _sysInfo(dns, 20)

def getRepofromAddonsDB(addonID):
    from sqlite3 import dbapi2 as database
    from glob import glob, escape
    # Der Ordner steht im Suchmuster: ein Wechsel des Arbeitsverzeichnisses gaelte fuer ganz Kodi und jedes Addon.
    addonsDB = sorted(glob(path.join(escape(translatePath('special://database/')), 'Addons*.db')), reverse=True)[0]
    dbcon = database.connect(addonsDB)
    dbcur = dbcon.cursor()
    select = ("SELECT origin FROM installed WHERE addonID = '%s'") % addonID
    dbcur.execute(select)
    match = dbcur.fetchone()
    dbcon.close()
    if match and len(match) > 0:
         repo = match[0]
    else:
        repo = ''
    return repo
