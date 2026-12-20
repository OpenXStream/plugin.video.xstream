# -*- coding: utf-8 -*-
# Python 3
# filmo — reine Filmseite (Laravel, Katalog serverseitig gerendert). Der Hosterlink steht NICHT im HTML: je
# Sprache traegt ein Chip einen verschluesselten Payload (data-p), eingeloest erst beim Abspielen: CSRF-Token
# der Detailseite, POST /n -> Einmal-Token, GET /n/<Token> -> VOE. Sprache ueber die FLAGGENKLASSE, nicht das Label.

import concurrent.futures
import json
import re
from urllib.parse import quote_plus

from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser, cUtil

import xbmcgui

SITE_IDENTIFIER = 'filmo'
SITE_NAME = 'Filmo'
SITE_ICON = 'filmo.png'

# Label des Hero-Sliders der Startseite: der Slider traegt keinen Namen, seine Karten die Marker "NEU DIESE WOCHE"
# und "JETZT TRENDING" — das Label fasst beide zusammen.
HERO_TITLE = 'Neu & Trending'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'filmo.to')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)
URL_MAIN = 'https://' + DOMAIN
URL_MOVIES = URL_MAIN + '/movies'
URL_POPULAR = URL_MAIN + '/popular'
URL_GENRES = URL_MAIN + '/genres'
URL_COLLECTIONS = URL_MAIN + '/collections'
URL_LETTERS = URL_MAIN + '/letters'
URL_SEARCH = URL_MAIN + '/search?q=%s'
URL_MINT = URL_MAIN + '/n'      # Aufloesungs-Endpunkt, siehe Kopf

# Flaggenklasse -> (Anzeigelabel, prefLanguage-Wert). Nur was wir wirklich
# zuordnen koennen; alles andere erscheint mit dem Klartext der Seite und
# ausschliesslich unter der Einstellung "Alle".
LANG_FLAGS = {
    'de': ('(DE)', '1'),
    'gb': ('(EN)', '2'),
    'us': ('(EN)', '2'),
    'jp': ('(JPN)', '3'),
}

# DREI Kartenlayouts: Listen (Titel im alt des Posters), /popular (popular-spotlight-card__title), /search
# (movie-poster-grid-card__title und Spotlight-Karten). Deshalb je Karte: am Link auftrennen, dann die drei
# Titelquellen der Reihe nach — verschluckt keine Treffer, wenn auf einer Seite mehrere Layouts vorkommen.
_RE_CARD_SPLIT = re.compile(r'<a[^>]+href="https://%s/movies/([a-z0-9\-]+)"' % re.escape(DOMAIN))
_RE_TITLE_SOURCES = (
    # Hero-Slider (Neu & Trending): der Titel steht im Link selbst, direkt am Anfang des Kartenstuecks
    re.compile(r'\A[^>]*>\s*<div class="ft-packshot">\s*<span>\s*([^<]+?)\s*</span>'),
    re.compile(r'spotlight-card__title[^>]*>\s*([^<]+?)\s*<'),
    re.compile(r'grid-card__title[^>]*>\s*([^<]+?)\s*<'),
    re.compile(r'<img[^>]+alt="([^"]+)"'),
)
# BEWUSST KEIN Freitext-Fallback: die Karten des Hero-Sliders ueberlappen sich (jeder Film zweimal, der zweite
# Block traegt schon den Titel des NAECHSTEN) — ein Textknoten-Fallback haengte unbemerkt falsche Titel an. Karten
# ohne erkennbaren Titel bekommen den Slug: immer der richtige Film.
_RE_THUMB = re.compile(r'<img[^>]+src="([^"]+)"')
# Poster von der Detailseite fuer Karten ohne Poster: Hero-Slider, Breitbild-Reihen und die Spotlight-Treffer der
# Suche zeigen nur ein Breitbild, ein Logo oder nichts. Die uebrigen Listen bringen ihr Poster (/img/poster/) mit.
_RE_DETAIL_POSTER = re.compile(r'(https://%s/img/poster/[a-z0-9\-]+/[^"\s?]+)' % re.escape(DOMAIN))
_POSTER_OK = '/img/poster/'
_POSTER_LIST = '/img/poster/poster-grid/'    # die Groesse, in der die Listen ihre Poster fuehren (siehe _fetchPoster)
# Der Sammlungsname steht in einer eigenen Klasse, weit hinter dem Link (dazwischen die Poster-Vorschauen).
_RE_COLLECTION_TITLE = re.compile(r'collection-index-card__title[^>]*>\s*([^<]+?)\s*<')
# Reihenkopf der Start- und Beliebt-Seite: der Titel steht im h3, direkt gefolgt
# vom "Mehr anzeigen"-Link auf die zugehoerige Collection bzw. das Genre.
_RE_ROW_HEAD = re.compile(
    r'<h3[^>]*>\s*([^<]{2,60}?)\s*<a[^>]+href="https://%s/((?:collections|genres)/[a-z0-9\-]+)"' % re.escape(DOMAIN))
# Reihen ohne "Mehr anzeigen" haben keine Zielseite: getrennt wird an der Ueberschrift, nicht am Container (den
# gibt es in mehreren Varianten); alles bis zur naechsten gehoert zur Reihe. NUR Reihenkoepfe (class="mb-0"), die
# Kachel-Ueberschriften heissen headline__marker — sonst waeren die Bloecke zu klein fuer Filme.
_RE_ROW_SPLIT = re.compile(r'<h3[^>]*class="mb-0"[^>]*>\s*([^<]{2,60}?)\s*<')
# Genre-Links: der Name steht in einem <span> IM Link (Navigation: navbar-truncate-text, Uebersicht:
# typography-root), der Slug im href. Die Uebersicht traegt alle Genres, die Navigation nicht.
_RE_GENRE = re.compile(r'<a[^>]+href="https://%s/genres/([a-z0-9\-]+)"[^>]*>\s*<span[^>]*>\s*([^<]{2,40}?)\s*</span>' % re.escape(DOMAIN))
# Nur die Karten der Uebersicht, nicht die Reihen-Links aus Kopf- und Fussbereich —
# sonst wandern "Mehr anzeigen"-Ziele als Doubletten in die Liste.
_RE_COLLECTION_SPLIT = re.compile(
    r'<a[^>]+class="collection-index-card[^"]*"[^>]+href="https://%s/collections/([a-z0-9\-]+)"' % re.escape(DOMAIN))
_RE_PAGE = re.compile(r'[?&]page=(\d+)')

# Nicht jeder Hoster wird per Redirect erreicht: manche (z.B. Byse) liefern eine Zwischenseite mit dem externen
# Link. Das Muster greift jeden href, der NICHT auf die eigene Domain zeigt.
_RE_EXTERN = re.compile(r'href="(https?://(?!(?:www\.)?%s)[^"]+)"' % re.escape(DOMAIN))
_RE_CSRF = re.compile(r'<meta name="csrf-token" content="([^"]+)"')
# Eine provider-row je Sprache; der Split traegt die Zeilen auseinander.
_RE_LANGROW_SPLIT = re.compile(r'<div\s+class="provider-row"')
_RE_FLAG = re.compile(r'class="fi fi-(\w+)"')
_RE_LANG = re.compile(r'provider-row__lang"[^>]*>\s*([^<]+?)\s*<')
# Chip = ein Hoster in einer Sprachzeile. Hinter dem Namen stehen ein bis zwei
# Metadaten-Tags mit Quelle und Aufloesung (z.B. WEB und 720p, oder TS) — die
# werden mitgenommen, damit man in der Hosterliste sieht, was einen erwartet.
_RE_CHIP = re.compile(
    r'data-p="([^"]+)"[^>]*>.*?provider-chip__name"[^>]*>\s*([^<]+?)\s*<'
    r'(.*?)(?=data-p="|</div></div>|$)', re.DOTALL)
_RE_CHIP_TAG = re.compile(r'provider-chip__metadata-tag"[^>]*>\s*([^<]{1,12}?)\s*<')
_RE_RES = re.compile(r'^(\d{3,4})p?$', re.I)


def load():
    logger.info('Load %s' % SITE_NAME)
    # Beim Betreten des Hauptmenues den gemerkten Suchbegriff verwerfen, sonst
    # wuerde die Suche beim naechsten Aufruf wortlos das alte Ergebnis zeigen.
    xbmcgui.Window(10000).clearProperty('xstream.%s.lastSearchText' % SITE_IDENTIFIER)
    # Fuer JEDEN Eintrag ein frischer ParameterHandler: ein wiederverwendeter vererbt die zuletzt gesetzte sUrl
    # (der Kollektionen-Eintrag luede sonst /movies statt /collections, die Liste bliebe leer).
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30881), SITE_IDENTIFIER, 'showRows'), params)  # Startseite

    params = ParameterHandler()
    params.setParam('sUrl', URL_MOVIES)
    # Die drei oberen Menuepunkte heissen wie die Navigation der Website ("Startseite", "Filme", "Beliebt") und
    # stehen in deren Reihenfolge — der Nutzer soll wiedererkennen, was er im Browser sieht.
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showEntries'), params)

    params = ParameterHandler()
    params.setParam('sUrl', URL_POPULAR)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30874), SITE_IDENTIFIER, 'showRows'), params)  # Beliebt

    params = ParameterHandler()
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenres'), params)   # Genre
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30543), SITE_IDENTIFIER, 'showCollections'), params)  # Kollektionen
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30814), SITE_IDENTIFIER, 'showLetters'), params)  # A-Z
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'), params)   # Suche
    cGui().setEndOfDirectory()


def _request(sUrl, ignoreErrors=False, caching=True):
    """Seite holen (caching=False fuer die Hosterliste: Hoster kommen immer frisch). Deutsch kommt ueber die
    Accept-Language-Zeile des Browser-Profils (de vorn). Zeilenumbrueche entfernt schon der requestHandler, deshalb
    kommen die Regexes ohne DOTALL ueber Tag-Grenzen.
    """
    oRequest = cRequestHandler(sUrl, caching=caching, ignoreErrors=ignoreErrors)
    return oRequest.request()


def showRows():
    """Reihen einer Uebersichtsseite als Ordner (wie netzkino.showStart): Start- und Beliebt-Seite bestehen aus
    Reihen, die per "Mehr anzeigen" auf eine Collection oder ein Genre zeigen — die Gliederung der Seite wird
    uebernommen, dynamisch, nichts fest verdrahtet.
    """
    oGui = cGui()
    params = ParameterHandler()
    entryUrl = params.getValue('sUrl') or URL_MAIN
    sHtmlContent = _request(entryUrl)

    seen = set()
    seenTitles = set()

    # 0) Der Hero-Slider ganz oben: kein eigenes Label auf der Website (HERO_TITLE); die Filme liegen im Bereich
    # VOR der ersten Reihenueberschrift.
    mFirstRow = _RE_ROW_SPLIT.search(sHtmlContent)
    if mFirstRow and _RE_CARD_SPLIT.search(sHtmlContent[:mFirstRow.start()]):
        sHero = HERO_TITLE
        seen.add('__hero__')
        seenTitles.add(sHero)
        params = ParameterHandler()
        params.setParam('sUrl', entryUrl)
        params.setParam('sRow', '__hero__')
        oGui.addFolder(cGuiElement(sHero, SITE_IDENTIFIER, 'showEntries'), params)

    # 1) Reihen MIT Zielseite -> Ordner, der die Zielseite laedt
    for sTitle, sPath in _RE_ROW_HEAD.findall(sHtmlContent):
        if sPath in seen:
            continue
        seen.add(sPath)
        sTitle = cUtil.unescape(sTitle.strip())
        seenTitles.add(sTitle)
        params = ParameterHandler()
        params.setParam('sUrl', '%s/%s' % (URL_MAIN, sPath))
        oGui.addFolder(cGuiElement(sTitle, SITE_IDENTIFIER, 'showEntries'), params)

    # 2) Reihen OHNE Zielseite -> Ordner, der beim Oeffnen dieselbe Seite nochmal
    #    laedt und nur diesen einen Reihenblock ausliest. Ohne das fehlten auf
    #    /popular Highlights, Spotlight und Blockbuster & Kinostarts komplett.
    aParts = _RE_ROW_SPLIT.split(sHtmlContent)
    for i in range(1, len(aParts) - 1, 2):
        sTitle, sBlock = cUtil.unescape(aParts[i].strip()), aParts[i + 1]
        if sTitle in seenTitles or not _RE_CARD_SPLIT.search(sBlock):
            continue
        seenTitles.add(sTitle)
        seen.add(sTitle)
        params = ParameterHandler()
        params.setParam('sUrl', entryUrl)
        params.setParam('sRow', sTitle)
        oGui.addFolder(cGuiElement(sTitle, SITE_IDENTIFIER, 'showEntries'), params)

    if not seen:
        # Keine Reihen gefunden — dann die Seite als flache Liste zeigen, damit
        # der Eintrag nicht leer bleibt.
        showEntries(entryUrl)
        return
    oGui.setEndOfDirectory()


def showGenres():
    oGui = cGui()
    params = ParameterHandler()
    sHtmlContent = _request(URL_GENRES)
    seen = set()
    for sSlug, sName in _RE_GENRE.findall(sHtmlContent):
        if sSlug in seen:
            continue
        seen.add(sSlug)
        oGuiElement = cGuiElement(sName.strip() or sSlug.replace('-', ' ').title(), SITE_IDENTIFIER, 'showEntries')
        params.setParam('sUrl', '%s/%s' % (URL_GENRES, sSlug))
        oGui.addFolder(oGuiElement, params)
    if not seen:
        oGui.showInfo()
    oGui.setEndOfDirectory()


def showCollections():
    """Sammlungs-Uebersicht, paginiert wie die Filmlisten (die Sammlungen stehen auf mehreren Seiten)."""
    oGui = cGui()
    params = ParameterHandler()
    entryUrl = params.getValue('sUrl') or ''
    if '/collections' not in entryUrl:
        entryUrl = URL_COLLECTIONS   # gegen versehentlich geerbte Parameter
    sHtmlContent = _request(entryUrl)
    seen = set()
    # Der Name steht NICHT am Link, sondern als Textknoten in der Karte —
    # deshalb wie bei den Filmen am Link auftrennen und im Stueck suchen.
    aParts = _RE_COLLECTION_SPLIT.split(sHtmlContent)
    for i in range(1, len(aParts) - 1, 2):
        sSlug, sChunk = aParts[i], aParts[i + 1]
        if sSlug in seen:
            continue
        seen.add(sSlug)
        mName = _RE_COLLECTION_TITLE.search(sChunk)
        sName = cUtil.unescape(mName.group(1).strip()) if mName else ''
        oGuiElement = cGuiElement(sName or sSlug.replace('-', ' ').title(),
                                  SITE_IDENTIFIER, 'showEntries')
        params.setParam('sUrl', '%s/%s' % (URL_COLLECTIONS, sSlug))
        oGui.addFolder(oGuiElement, params)
    if not seen:
        oGui.showInfo()
    _addNextPage(oGui, params, entryUrl, sHtmlContent, 'showCollections')
    oGui.setEndOfDirectory()


def showLetters():
    """A-Z-Index ueber 0-9 und a bis z ('all' = wie /movies, 'other' = „#" stehen auch unter ihren Buchstaben).
    Die Buchstabenseiten fuehren auch Titel mit anderem Anfangsbuchstaben — so liefert es die Seite selbst.
    """
    oGui = cGui()
    params = ParameterHandler()
    for sLetter in ['0-9'] + [chr(c) for c in range(ord('a'), ord('z') + 1)]:
        oGuiElement = cGuiElement(sLetter.upper(), SITE_IDENTIFIER, 'showEntries')
        params.setParam('sUrl', '%s/%s' % (URL_LETTERS, sLetter))
        oGui.addFolder(oGuiElement, params)
    oGui.setEndOfDirectory()


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl:
        entryUrl = params.getValue('sUrl')

    sHtmlContent = _request(entryUrl, ignoreErrors=(sGui is not False))
    # Kommt der Aufruf aus einer Reihe ohne eigene Zielseite, wird nur deren
    # Block ausgewertet — siehe showRows().
    sRow = params.getValue('sRow')
    if sRow == '__hero__':
        # Alles vor der ersten Reihenueberschrift ist der Hero-Slider.
        mFirstRow = _RE_ROW_SPLIT.search(sHtmlContent)
        if mFirstRow:
            sHtmlContent = sHtmlContent[:mFirstRow.start()]
        params.setParam('sRow', '')
        sRow = ''
    if sRow:
        aParts = _RE_ROW_SPLIT.split(sHtmlContent)
        for i in range(1, len(aParts) - 1, 2):
            if cUtil.unescape(aParts[i].strip()) == sRow:
                sHtmlContent = aParts[i + 1]
                break
        params.setParam('sRow', '')
    aResult = _parseCards(sHtmlContent)
    # Suche: die Seite nimmt den Apostroph zeichengenau, und ihre Titel tragen beide Formen — die zweite Form
    # wird dazugefragt, ihre Karten laufen unten durch dieselbe Entdopplung (Slug); geblaettert wird ueber die erste.
    for sForm in (cParser.apostropheForms(sSearchText)[1:] if sSearchText else []):
        aResult = aResult + _parseCards(_request(URL_SEARCH % quote_plus(sForm), ignoreErrors=True) or '')
    if not aResult:
        if not sGui:
            oGui.showInfo()
        return

    # Karten ohne Poster holen es parallel von der Detailseite: das Cover steht in der Adresse, Kodi fuehrt den
    # Gesehen-Haken je Adresse.
    aOhnePoster = sorted({sSlug for sSlug, sThumb, sName in aResult if _POSTER_OK not in sThumb})
    dPoster = {}
    if aOhnePoster:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(aOhnePoster))) as oPool:
            dPoster = dict(zip(aOhnePoster, oPool.map(_fetchPoster, aOhnePoster)))
    total = len(aResult)
    seen = set()
    for sSlug, sThumb, sName in aResult:
        # Entdoppelt wird NUR ueber den Slug: ein Titel-Abgleich (der Hero-Slider fuehrt jede Karte zweimal) wuerfe
        # in den normalen Listen echte Filme mit aehnlichem Titel weg.
        sKey = sSlug.strip('/').lower()
        if sKey in seen:
            continue
        seen.add(sKey)
        sName = cUtil.unescape(sName.strip())
        # BEWUSST KEIN Titelfilter bei der Suche: filmo sucht serverseitig auch ueber Original- und
        # Alternativtitel ("star wars" findet "Krieg der Sterne") — ein Abgleich mit dem Suchwort
        # wuerfe genau diese Treffer weg. Wie bei animetoast.
        if _POSTER_OK not in sThumb:
            sThumb = dPoster.get(sSlug) or sThumb
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setMediaType('movie')
        oGuiElement.setThumbnail(sThumb)
        oGuiElement.setTitle(sName)
        params.setParam('entryUrl', '%s/%s' % (URL_MOVIES, sSlug))
        params.setParam('sName', sName)
        oGui.addFolder(oGuiElement, params, False, total)

    if not sGui:
        _addNextPage(oGui, params, entryUrl, sHtmlContent)
        oGui.setView('movies')
        oGui.setEndOfDirectory()


def _cleanThumb(sUrl):
    """Query aus der Bild-URL entfernen: das `?format=webp` zerreisst als Parameter die plugin://-Adresse
    (Kodi liest den Rest falsch, der Titel spielt nicht); ohne Query liefert der Server dasselbe Bild.
    """
    return sUrl.split('?')[0] if sUrl else sUrl


def _fetchPoster(sSlug):
    """Poster von der Detailseite, nur fuer Karten ohne brauchbares Bild. Zurueck kommt die Groesse der Listen
    (/img/poster/poster-grid/<Kennung>, dieselbe Kennung): das Poster steht in der Adresse des Eintrags, und Kodi
    fuehrt Gesehen-Haken und Fortsetzen-Punkt je Adresse.
    """
    try:
        m = _RE_DETAIL_POSTER.search(_request('%s/%s' % (URL_MOVIES, sSlug), ignoreErrors=True))
        return re.sub(r'/img/poster/[a-z0-9\-]+/', _POSTER_LIST, _cleanThumb(m.group(1)), count=1) if m else ''
    except Exception:
        return ''   # ein fehlendes Cover darf die Liste nicht kippen


def _parseCards(sHtmlContent):
    """Filmkarten einer Listenseite als (slug, thumb, name): getrennt wird am Link zur Detailseite, der Titel kommt
    aus der ersten Quelle, die etwas liefert.
    """
    aCards = []
    aParts = _RE_CARD_SPLIT.split(sHtmlContent)
    # split() liefert [Vorspann, slug1, Rest1, slug2, Rest2, …]
    for i in range(1, len(aParts) - 1, 2):
        sSlug, sChunk = aParts[i], aParts[i + 1]
        sName = ''
        for oPattern in _RE_TITLE_SOURCES:
            m = oPattern.search(sChunk)
            if m and m.group(1).strip():
                sName = m.group(1).strip()
                break
        if not sName:
            sName = sSlug.replace('-', ' ').title()
        mThumb = _RE_THUMB.search(sChunk)
        # Dasselbe Poster fuehrt die Seite je Liste in einer anderen Groesse (poster-grid, tile): eine Groesse fuer alle,
        # sonst truege derselbe Film je Liste eine andere Adresse (Kodi fuehrt den Gesehen-Haken je Adresse).
        sThumb = re.sub(r'/img/poster/[a-z0-9\-]+/', _POSTER_LIST, _cleanThumb(mThumb.group(1)), count=1) if mThumb else ''
        aCards.append((sSlug, sThumb, sName))
    return aCards


def _addNextPage(oGui, params, entryUrl, sHtmlContent, sFunction='showEntries'):
    """Naechste Seite ueber ?page=N. Der Paginator ist GEKUERZT (1 2 3 ... 159 160), fuehrt aber auf jeder Seite
    die LETZTE Nummer mit — `max()` traegt also; auf der letzten Seite faellt sie weg. Wer das Muster anfasst: nur die
    hoechste Zahl muss im Markup stehen, nicht alle.
    """
    aPages = [int(p) for p in _RE_PAGE.findall(sHtmlContent)]
    if not aPages:
        return
    m = _RE_PAGE.search(entryUrl)
    iCurrent = int(m.group(1)) if m else 1
    if iCurrent >= max(aPages):
        return
    sBase = re.sub(r'[?&]page=\d+', '', entryUrl)
    sSep = '&' if '?' in sBase else '?'
    params.setParam('sUrl', '%s%spage=%d' % (sBase, sSep, iCurrent + 1))
    # Die hoechste Zahl der Leiste ist das Listenende (siehe Docstring) — daraus
    # die Seitenlage fuer den Weiter-Eintrag.
    oGui.addNextPage(SITE_IDENTIFIER, sFunction, params, cGui.pageInfo(iCurrent, max(aPages)))


def showHosters():
    """Sprachzeilen der Detailseite in Hoster-Dicts uebersetzen. Aufgeloest wird hier NICHT: der Payload data-p
    wandert als 'link' mit und wird erst in getHosterUrl eingeloest (sonst je Hosterliste ein Dutzend Requests).
    """
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')
    sPrefLang = cConfig().getSetting('prefLanguage', '0')
    sHtmlContent = _request(entryUrl, caching=False)

    hosters = []
    for sRow in _RE_LANGROW_SPLIT.split(sHtmlContent)[1:]:
        mFlag = _RE_FLAG.search(sRow)
        mLang = _RE_LANG.search(sRow)
        sFlag = mFlag.group(1).lower() if mFlag else ''
        sLabel, sLangPref = LANG_FLAGS.get(sFlag, ('', ''))
        if not sLabel:
            # Unbekannte Sprache: den Klartext der Seite nehmen (JPN, POR, KOR …)
            sLabel = '(%s)' % mLang.group(1).strip() if mLang else ''
        # Filter nach der Spracheinstellung: was keiner Sprache zugeordnet ist, erscheint nur unter "Alle"
        # (wie serienstream und burningseries; das Sprachmerkmal ist hier die Flagge, siehe Kopf).
        if sPrefLang in ('1', '2', '3') and sLangPref != sPrefLang:
            continue
        for sPayload, sHosterName, sRest in _RE_CHIP.findall(sRow):
            sHosterName = sHosterName.strip()
            if cConfig().isBlockedHoster(sHosterName)[0]:
                continue  # Hoster aus settings.xml oder deaktivierten Resolver ausschliessen
            # Tags aufteilen: eine reine Zahl ist die Aufloesung, alles andere
            # (WEB, TS, HDTV …) beschreibt die Quelle.
            aTags = [t.strip() for t in _RE_CHIP_TAG.findall(sRest) if t.strip()]
            sQuality = ''
            aSource = []
            for sTag in aTags:
                mRes = _RE_RES.match(sTag)
                if mRes and not sQuality:
                    sQuality = mRes.group(1)
                else:
                    aSource.append(sTag)
            sInfo = ' '.join(x for x in (sLabel, ' '.join(aSource),
                                         '[%sp]' % sQuality if sQuality else '') if x)
            hosters.append({
                'link': sPayload,
                'name': sHosterName,
                'displayedName': '%s [I]%s[/I]' % (sHosterName, sInfo) if sInfo else sHosterName,
                'resolveable': True,
                # languageCode IMMER setzen (notfalls leer): hoster.py sortiert
                # danach und wuerde bei gemischten Typen mit TypeError abbrechen.
                'languageCode': sLabel or '',
            })
            if sQuality:
                hosters[-1]['quality'] = sQuality

    if hosters:
        hosters.append('getHosterUrl')
    else:
        cGui().showLanguage()
    return hosters


def getHosterUrl(sUrl=False):
    """Verschluesselten Payload gegen den echten Hosterlink tauschen. Der CSRF-Token gilt nur zusammen mit der
    Session: die Detailseite wird unmittelbar davor frisch geholt (nie aus dem Cache — ein alter Token passt nach
    Ablauf der Sitzung nicht zum neuen Cookie, 419).
    """
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')

    sHtmlContent = _request(entryUrl, caching=False)
    mToken = _RE_CSRF.search(sHtmlContent)
    if not mToken:
        logger.error('%s: kein CSRF-Token auf %s' % (SITE_NAME, entryUrl))
        return [{'streamUrl': '', 'resolved': False}]

    # Der Payload MUSS ueber data= gehen: der requestHandler wertet _aParameters nur im GET-Zweig aus, ein POST
    # ohne data wird zum GET und /n antwortet mit 405.
    oRequest = cRequestHandler(URL_MINT, caching=False, method='POST', data={'p': sUrl})
    oRequest.addHeaderEntry('X-CSRF-TOKEN', mToken.group(1))
    oRequest.addHeaderEntry('X-Requested-With', 'XMLHttpRequest')
    oRequest.addHeaderEntry('Referer', entryUrl)
    oRequest.addHeaderEntry('Accept', 'application/json, text/plain, */*')
    sResponse = oRequest.request()

    try:
        sMintToken = json.loads(sResponse).get('x', '')
    except ValueError:
        logger.error('%s: unerwartete Antwort von %s: %s' % (SITE_NAME, URL_MINT, str(sResponse)[:120]))
        return [{'streamUrl': '', 'resolved': False}]
    if not sMintToken:
        logger.error('%s: kein Token in der Antwort' % SITE_NAME)
        return [{'streamUrl': '', 'resolved': False}]

    # Der Token-Aufruf endet bei den meisten Hostern per Redirect beim Ziel (getRealUrl genuegt); Hoster wie Byse
    # verlinkt die Seite ueber eine Zwischenseite (_RE_EXTERN) — dort steht noch unsere Domain, der echte Link im
    # HTML. Deshalb wird die Antwort bei Bedarf ausgewertet.
    oFinal = cRequestHandler('%s/%s' % (URL_MINT, sMintToken), caching=False)
    oFinal.addHeaderEntry('Referer', entryUrl)
    sFinalHtml = oFinal.request()
    sStreamUrl = oFinal.getRealUrl()

    if DOMAIN in sStreamUrl:
        mExtern = _RE_EXTERN.search(sFinalHtml or '')
        if not mExtern:
            logger.error('%s: kein externer Link auf der Weiterleitungsseite %s'
                         % (SITE_NAME, sStreamUrl))
            return [{'streamUrl': '', 'resolved': False}]
        sStreamUrl = mExtern.group(1)

    return [{'streamUrl': sStreamUrl, 'resolved': False}]


def showSearch():
    # Der Suchbegriff wird in einer Window-Property gemerkt: kehrt man nach dem
    # Abspielen in die Trefferliste zurueck, wird nicht erneut nach der Eingabe
    # gefragt. Geleert wird sie in load(). Hausstil wie in allen Site-Files.
    win = xbmcgui.Window(10000)
    sKey = 'xstream.%s.lastSearchText' % SITE_IDENTIFIER
    sSearchText = win.getProperty(sKey)
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText:
            return
        win.setProperty(sKey, sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _search(oGui, sSearchText):
    showEntries(URL_SEARCH % quote_plus(sSearchText), oGui, sSearchText)
