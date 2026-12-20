# -*- coding: utf-8 -*-
# Python 3

import ast
import json
import re
import threading

from resources.lib.handler.requestHandler import cRequestHandler, REQUEST_ERRORS
from resources.lib.config import cConfig
from resources.lib.logger import logger
from urllib.parse import quote_plus
from resources.lib.tools import cParser, infoDialog, keyRejected, keySwitch


def _titleKey(sTitle):
    """Vergleichsschluessel fuer die Trefferwahl der Titelsuche: Kleinschreibung, nur Buchstaben und Ziffern —
    Schreibvarianten fallen zusammen ("Dragon Ball Super: Broly" und "Dragonball Super: Broly"), sonst gewaenne
    ein Namensvetter in TMDB-Reihenfolge.
    """
    return re.sub(r'[\W_]+', '', str(sTitle or '').lower())


def _ohneLeereKlammer(sName):
    """Suchbegriff ohne die Klammer, die vom herausgeloesten Jahr bleibt: der Titel traegt das Jahr der Seite
    („Testfilm (2020)", getTitle), die Namenssuche loescht nur die Ziffern — sonst ginge „Testfilm ( )" an TMDB.
    """
    return re.sub(' +', ' ', re.sub(r'\(\s*\)', ' ', sName)).strip()


def _pickByTitle(aResults, sName, sYear, aFields, sDateField):
    """Treffer mit gleichem Titelschluessel waehlen: mit Jahr der erste Namenstreffer (TMDB-Reihenfolge), dessen
    Datum hoechstens ZWEI Jahre abweicht (Seiten fuehren oft das deutsche Start- oder Produktionsjahr), erst ueber
    Titel, dann Originaltitel; sonst der erste Namenstreffer, Titel vor Originaltitel. '' ohne Treffer.
    """
    nameKey = _titleKey(sName)
    aHitsByField = [[m for m in aResults if _titleKey(m.get(sField)) == nameKey] for sField in aFields]
    if sYear:
        for aHits in aHitsByField:
            for m in aHits:
                sDate = (m.get(sDateField) or '')[:4]
                if sDate.isdigit() and abs(int(sYear) - int(sDate)) <= 2:
                    return m
    for aHits in aHitsByField:
        if aHits:
            return aHits[0]
    return ''

# Zentrale TMDB-Schluesselverwaltung, Reihenfolge = Probier-Reihenfolge; _call() rotiert bei status_code 7/10/25
# oder JSON-Fehler zum naechsten. Ein eigener Schluessel (tmdb_user_api_key) kommt zuerst, sonst die Standard-
# Schluessel; lehnt TMDB den eigenen ab, kommt eine Einblendung und er faellt fuer den Aufruf raus (_ownKeyRejected).
_TMDB_DEFAULT_KEYS = [
    '86dd18b04874d9c94afadde7993d94e3',  # primary
    '0b529d296545c2545a68db5cb903cd94',  # backup
]
logger.secret(*_TMDB_DEFAULT_KEYS)    # eingebaute Schluessel stehen in keiner Logzeile im Klartext
_user_tmdb_key = (cConfig().getSetting('tmdb_user_api_key') or '').strip()
TMDB_API_KEYS = ([_user_tmdb_key] + _TMDB_DEFAULT_KEYS) if _user_tmdb_key else list(_TMDB_DEFAULT_KEYS)
if not TMDB_API_KEYS:
    # Gar kein Schluessel (Standard-Schluessel entfernt, keiner eingetragen): _call fragt TMDB nicht und liefert {}
    # wie bei lauter abgelehnten — TMDB Info und Browser melden „Kein Eintrag", Trailer mit TMDB-ID kommen noch ueber
    # KinoCheck. Abgelaufene Standard-Schluessel trotzdem austauschen, nicht ersatzlos loeschen.
    logger.warning('TMDB: kein API Key (keine Standard-Schluessel, kein eigener in den Einstellungen)')

# Schuetzt TMDB_API_KEYS gegen gleichzeitiges Aussortieren eines Schluessels.
_keyLock = threading.Lock()


def hasKey():
    """Ein TMDB-Schluessel ist da (eigener oder Standard): der Schalter des TMDB-Browsers im Hauptmenue, wie BurningSeries
    ohne 2Captcha-Schluessel (tools.keySwitch).
    """
    return keySwitch(''.join(TMDB_API_KEYS[:1]))[0]


def keyMissing():
    """Ohne Schluessel fragt keine TMDB-Funktion an: TMDB Info und der Browser (etwa aus einem Favoriten) sagen das, statt
    „Kein Eintrag gefunden" zu melden. True, wenn keiner da ist.
    """
    if hasKey():
        return False
    infoDialog(cConfig().getLocalizedString(30836), heading='TMDB', icon='ERROR', time=10000)
    return True


def _keyName(sKey):
    # Fuer das Log: WELCHER Schluessel, ohne ein Zeichen daraus (Logs gehen im Support an Fremde).
    if sKey == _user_tmdb_key:
        return 'eigener'
    if sKey in _TMDB_DEFAULT_KEYS:
        return 'Standard %d' % (_TMDB_DEFAULT_KEYS.index(sKey) + 1)
    return '?'


def _ownKeyRejected(sKey):
    """Lehnt TMDB den EIGENEN Schluessel ab (ungueltig oder gesperrt): Einblendung wie beim 2Captcha-Schluessel
    (tools.keyRejected), und er faellt fuer den Aufruf aus TMDB_API_KEYS (sonst fragte jede Abfrage zuerst ihn).
    Abgelehnte Standard-Schluessel bleiben, nur im Log; das Limit (429, Code 25) ist kein Schluesselfehler.
    """
    if not sKey or sKey != _user_tmdb_key:
        return
    with _keyLock:
        if sKey in TMDB_API_KEYS:
            TMDB_API_KEYS.remove(sKey)
    keyRejected('TMDB', 30917)


# Bildgroessen fest (die Einstellungen dazu sind ausgebaut, das sind ihre Standardwerte): w342 = 342x513, w1280 =
# 1280x720; Folgenbilder und Fotos der Besetzung laufen ueber dieselbe Posteradresse. Der TMDB-Browser nimmt eigene.
IMAGE_URL = 'https://image.tmdb.org/t/p/'
POSTER_SIZE = 'w342'
FANART_SIZE = 'w1280'

# TMDB-Genre-ID "Dokumentarfilm" (genre/movie/list): die Filmsuche waehlt zuerst unter Treffern mit Genre und
# ohne Doku. Die ID bleibt fest, sie ist TMDBs Schluessel (wie with_genres=<id> im Browser); NAMEN aus getGenreList.
_GENRE_DOKU = 99

class cTMDB:
    URL = 'https://api.themoviedb.org/3/'
    URL_TRAILER = 'plugin://plugin.video.youtube/play/?video_id=%s'
    # Fest Deutsch (die Einstellung "TMDB Sprache" ist ausgebaut): ohne Sprache liefert TMDB Englisch — deshalb ein
    # fester Wert statt einer leeren Einstellung. trailer.py sucht zusaetzlich Englisch ueber lang='en'.
    TMDB_LANGUAGE = 'de'
    # Listen von TMDB (Genres je Typ, Sprachnamen) je (Sprache, Abfrage), hoechstens einmal je Kodi-Aufruf (_tmdbList,
    # Klassenattribut = ein Klick); der Lock schuetzt sie gegen gleichzeitigen Zugriff.
    _lists = {}
    _listLock = threading.Lock()

    def __init__(self, api_key='', lang=TMDB_LANGUAGE):
        # api_key Parameter wird ignoriert — Backwards-Compat-Signatur.
        # Key-Verwaltung laeuft zentral ueber TMDB_API_KEYS + Auto-Rotation in _call().
        aKeys = list(TMDB_API_KEYS)   # Kopie: ein Thread kann den eigenen Schluessel gerade aussortieren
        self.api_key = aKeys[0] if aKeys else ''  # leer = kein Schluessel (siehe oben)
        self.lang = lang
        self.poster = IMAGE_URL + POSTER_SIZE
        self.fanart = IMAGE_URL + FANART_SIZE


    def search_movie_name(self, name, year='', page=1, advanced='false'):
        name = re.sub(' +', ' ', name)
        # Zusaetze der Seite entfernen („... Ger Sub", „(Unrated)", „*Subbed*", „(US)" ...) —
        # mit Zusatz findet TMDB den Film nicht (Trailer, TMDB-Info, Metadaten). Die Regeln stehen
        # EINMAL in cParser.stripTitleNotes, Weitere Quellen nutzt dieselben.
        name = cParser.stripTitleNotes(name)
        if year:
            name = re.sub(year, ' ', name) #Wenn das Jahr im Namen auftaucht dann das Jahr löschen
        term = quote_plus(_ohneLeereKlammer(name))
        meta = self._call('search/movie', 'query=' + term + '&page=' + str(page))
        if 'errors' not in meta and 'status_code' not in meta:
            if 'total_results' in meta and meta['total_results'] != 0:
                movie = ''
                if meta['total_results'] == 1:
                    movie = meta['results'][0]
                else:
                    # Exception Handling notwendig da TMDb in seltenen Fällen keine genre_ids mitliefert
                    try:
                        aCandidates = [m for m in meta['results'] if m['genre_ids'] and _GENRE_DOKU not in m['genre_ids']]
                    except Exception:
                        aCandidates = []
                    movie = _pickByTitle(aCandidates, name, year, ('title', 'original_title'), 'release_date')
                    if not movie:
                        for searchMovie in meta['results']:
                            if searchMovie['genre_ids'] and _GENRE_DOKU not in searchMovie['genre_ids']:
                                if year:
                                    if 'release_date' in searchMovie and searchMovie['release_date']:
                                        release_date = searchMovie['release_date']
                                        yy = release_date[:4]
                                        if int(year) - int(yy) > 1:
                                            continue
                                movie = searchMovie
                                break
                    if not movie:
                        movie = meta['results'][0]
                if advanced == 'true':
                    tmdb_id = movie['id']
                    meta = self.search_movie_id(tmdb_id)
                else:
                    meta = movie
        else:
            meta = {}
        return meta

    def search_movie_id(self, movie_id, append_to_response='append_to_response=trailers,credits'):
        result = self._call('movie/' + str(movie_id), append_to_response)
        # Leer bleibt leer (Netzfehler, unbekannte ID): mit nur der ID darin galte die Antwort als Treffer, und
        # "TMDB Info" oeffnete ohne Inhalt statt zu melden.
        if result:
            result['tmdb_id'] = movie_id
        return result

    def search_tvshow_name(self, name, year='', page=1, advanced='false'):
        # Zusaetze der Seite und die englischen Staffelformen samt S01E02 („Kaiju No. 8 2nd Season
        # Ger Sub", „Sandokan S01 E01 (DE)") — VOR dem Kleinschreiben, die Kuerzel-Regel „(US)" braucht
        # die Grossbuchstaben. Regeln in cParser, Weitere Quellen nutzt dieselben.
        name = cParser.stripTitleNotes(cParser.stripSeasonForms(name))
        name = name.lower()
        # Format A („- Staffel N") und C („Staffel N"): Nummer mit [0-9] — mit [1-9] bliebe bei Staffel 10, 20, 30 …
        # die 0 am Namen haengen („name0"), TMDB faende nichts
        if '- staffel' in name:
            name = re.sub(r'\s-\s\wtaffel[^>]([0-9\-]+)', '', name)
        elif re.search(r'-\s*\d+\s+staffel', name):
            # Format B (z.B. Megakino): "show - 1 staffel" — bis zum Zeilenende schneiden, nicht nur bis
            # "staffel": dahinter steht oft noch das Jahr ("lanterns - 1 staffel (2026)"), sonst bliebe "( )"
            # stehen und TMDB faende nichts
            name = re.sub(r'\s*-\s*\d+\s+staffel\b.*$', '', name)
        elif 'staffel' in name:
            name = re.sub(r'\s\wtaffel[^>]([0-9\-]+)', '', name)
        if year:
            name = re.sub(year, ' ', name) #Wenn das Jahr im Namen auftaucht dann das Jahr löschen
        term = quote_plus(_ohneLeereKlammer(name))
        meta = self._call('search/tv', 'query=' + term + '&page=' + str(page))
        if 'errors' not in meta and 'status_code' not in meta:
            if 'total_results' in meta and meta['total_results'] != 0:
                movie = ''
                if meta['total_results'] == 1:
                    movie = meta['results'][0]
                else:
                    movie = _pickByTitle(meta['results'], name, year, ('name', 'original_name'), 'first_air_date')
                    if not movie:
                        movie = meta['results'][0]
                if advanced == 'true':
                    tmdb_id = movie['id']
                    meta = self.search_tvshow_id(tmdb_id)
                else:
                    meta = movie
        else:
            meta = {}
        return meta

    def search_tvshow_id(self, show_id, append_to_response='append_to_response=external_ids,videos,credits'):
        result = self._call('tv/' + str(show_id), append_to_response)
        if result:   # wie search_movie_id: leer bleibt leer
            result['tmdb_id'] = show_id
        return result

    def get_meta(self, media_type, name, imdb_id='', tmdb_id='', year='', season='', episode='', advanced='false'):
        name = re.sub(' +', ' ', name)
        meta = {}
        if media_type == 'movie':
            if tmdb_id:
                meta = self.search_movie_id(tmdb_id)
            elif name:
                meta = self.search_movie_name(name, year, advanced=advanced)
        elif media_type == 'tvshow':
            if tmdb_id:
                meta = self.search_tvshow_id(tmdb_id)
            elif name:
                meta = self.search_tvshow_name(name, year, advanced=advanced)
        # Ohne id ist es kein Treffer: die Namenssuche gibt bei 0 Treffern TMDBs rohe Antwort zurueck (page, results,
        # total_pages, total_results) — die stuende sonst als vier Werte am Listeneintrag. Leer bleibt leer.
        if not meta or 'id' not in meta:
            return {}
        return self._format(meta, name, 'tv' if media_type == 'tvshow' else 'movie')

    def getUrl(self, url, page=1, term=''):
        try:
            if term:
                term = term + '&page=' + str(page)
            else:
                term = 'page=' + str(page)
            result = self._call(url, term)
        except Exception:
            return False
        return result

    def _call(self, action, append_to_response=''):
        # Alle Keys probieren, aktueller zuerst: Rotation bei HTTP 401 (ungueltig/gesperrt) und 429 (Limit), bei
        # status_code 7/10/25 in einer 200er-Antwort oder ohne parseable JSON (HTML-Fehlerseite); jeder andere
        # Netzfehler-Sentinel beendet den Aufruf, siehe unten.
        aKeys = list(TMDB_API_KEYS)   # Kopie wie in __init__
        if self.api_key not in aKeys:
            # Der eigene Schluessel wurde in diesem Aufruf abgelehnt und aussortiert (_ownKeyRejected)
            self.api_key = aKeys[0] if aKeys else ''
        if not self.api_key:
            return {}  # kein Schluessel: keine Anfrage (Logzeile einmal beim Laden des Moduls)
        keys_to_try = [self.api_key] + [k for k in aKeys if k != self.api_key]
        for key in keys_to_try:
            url = '%s%s?language=%s&api_key=%s' % (self.URL, action, self.lang, key)
            if append_to_response:
                url += '&%s' % append_to_response
            # ssl_verify=True: die Adresse traegt den Schluessel, das Zertifikat wird deshalb auch dann
            # geprueft, wenn die Einstellung „SSL Zertifikate pruefen" aus ist
            oRequestHandler = cRequestHandler(url, ignoreErrors=True, ssl_verify=True)
            response = oRequestHandler.request()
            if response in REQUEST_ERRORS:
                # Einen ungueltigen oder gesperrten Schluessel (Code 7/10) meldet TMDB als HTTP 401, das Limit
                # (Code 25) als 429 — beide kommen als Sentinel an (der requestHandler gibt jeden HTTP-Fehler so
                # zurueck). Am Status erkannt, naechster Schluessel.
                sStatus = str(oRequestHandler.getStatus())
                if sStatus in ('401', '429'):
                    logger.warning('TMDB API Key %s abgelehnt (HTTP %s)' % (_keyName(key), sStatus))
                    if sStatus == '401':
                        _ownKeyRejected(key)   # nur der eigene Schluessel wird gemeldet und aussortiert
                    continue
                # Timeout, Verbindung zu, Sperre: ein Netzfehler ist kein Schluesselproblem —
                # mit dem zweiten Schluessel liefe dieselbe Anfrage in dasselbe Timeout.
                logger.warning('TMDB: %s (%s)' % (response, action))
                return {}
            try:
                data = json.loads(response)
            except (ValueError, TypeError):
                logger.warning('TMDB API Key %s fehlgeschlagen (kein JSON)' % _keyName(key))
                continue
            # status_code 7 = Invalid API key, 10 = Suspended API key, 25 = Rate-Limit
            if 'status_code' in data and data['status_code'] in (7, 10, 25):
                logger.warning('TMDB API Key %s abgelehnt (status %s)' % (_keyName(key), data['status_code']))
                if data['status_code'] != 25:
                    _ownKeyRejected(key)   # wie beim HTTP 401 oben
                continue
            # Funktionierender Key — fuer naechste Requests dieser Instanz merken
            if key != self.api_key:
                self.api_key = key
                logger.info('TMDB API Key gewechselt auf: %s' % _keyName(key))
            # status_code 34 = Resource not found (kein Key-Issue, normaler Fall)
            if 'status_code' in data and data['status_code'] == 34:
                return {}
            return data
        logger.error('TMDB: Alle API Keys fehlgeschlagen!')
        return {}

    def _tmdbList(self, action, field=''):
        """Eine Liste von TMDB (Eintraege als Dicts, aus dem Antwortfeld `field` oder der Antwort selbst), hoechstens
        einmal je Kodi-Aufruf; leer, wenn TMDB nicht liefert (Logzeile), auch das gilt fuer den Rest des Aufrufs.
        Der requestHandler cacht die Antwort selbst. Nutzer: getGenreList, getLanguage.
        """
        key = (self.lang, action)
        with cTMDB._listLock:
            if key not in cTMDB._lists:
                data = self._call(action)
                items = data if not field else (data.get(field) if isinstance(data, dict) else None)
                items = [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []
                if not items:
                    logger.warning('TMDB: keine Liste %s (%s)' % (action, self.lang))
                cTMDB._lists[key] = items
            return cTMDB._lists[key]

    def getGenreList(self, media_type):
        """Genre-Liste von TMDB fuer media_type 'movie' oder 'tv' — [{'id': .., 'name': ..}, ...] in der
        Sprache dieser Instanz. Die EINE Quelle fuer Genre-Namen: Genre-Menue des TMDB-Browsers und
        getGenresFromIDs lesen hier.
        """
        return self._tmdbList('genre/%s/list' % media_type, 'genres')

    def getGenresFromIDs(self, genresID, media_type):
        # Suchtreffer tragen nur die IDs; die Namen kommen aus der Genre-Liste desselben Typs.
        # Eine ID, die die Liste nicht kennt, faellt weg.
        names = dict((g.get('id'), g.get('name')) for g in self.getGenreList(media_type))
        return [names[gid] for gid in genresID if names.get(gid)]

    def getLanguage(self, Language):
        # Englischer Name zu TMDBs Sprachcode (original_language: ISO 639-1 plus TMDB-eigene wie cn) aus
        # configuration/languages, der Liste, aus der die Codes stammen (TMDB fuehrt die Namen nur englisch oder nativ,
        # deshalb english_name). Ohne Liste bleibt der Code stehen.
        names = dict((x.get('iso_639_1'), x.get('english_name')) for x in self._tmdbList('configuration/languages'))
        return names.get(Language) or Language

    def _format(self, meta, name, media_type):
        # media_type = TMDB-Typ 'movie' oder 'tv' (fuer die Genre-Liste, falls nur genre_ids da sind)
        _meta = {}
        _meta['genre'] = ''
        if 'id' in meta:
            _meta['tmdb_id'] = meta['id']
        if 'backdrop_path' in meta and meta['backdrop_path']:
            _meta['backdrop_url'] = self.fanart + str(meta['backdrop_path'])
        if 'original_language' in meta and meta['original_language']:
            _meta['country'] = self.getLanguage(meta['original_language'])
        if 'original_title' in meta and meta['original_title']:
            _meta['originaltitle'] = meta['original_title']
        elif 'original_name' in meta and meta['original_name']:
            _meta['originaltitle'] = meta['original_name']
        if 'overview' in meta and meta['overview']:
            _meta['plot'] = meta['overview']
        if 'poster_path' in meta and meta['poster_path']:
            _meta['cover_url'] = self.poster + str(meta['poster_path'])
        if 'release_date' in meta and meta['release_date']:
            _meta['premiered'] = meta['release_date']
        elif 'first_air_date' in meta and meta['first_air_date']:
            _meta['premiered'] = meta['first_air_date']
        if 'premiered' in _meta and _meta['premiered'] and len(_meta['premiered']) == 10:
            _meta['year'] = int(_meta['premiered'][:4])
        # Budget und Einnahmen roh (Dollar); die Anzeigeform baut das Info-Fenster
        # nach der Oberflaechensprache (info.py)
        if 'budget' in meta and meta['budget']:
            _meta['budget'] = meta['budget']
        if 'revenue' in meta and meta['revenue']:
            _meta['revenue'] = meta['revenue']
        if 'status' in meta and meta['status']:
            _meta['status'] = meta['status']
        duration = 0
        if 'runtime' in meta and meta['runtime']:
            duration = int(meta['runtime'])
        elif 'episode_run_time' in meta and meta['episode_run_time']:
            duration = int(meta['episode_run_time'][0])
        if duration > 1:
            _meta['duration'] = duration
        if 'tagline' in meta and meta['tagline']:
            _meta['tagline'] = meta['tagline']
        if 'vote_average' in meta and meta['vote_average']:
            _meta['rating'] = meta['vote_average']
        if 'vote_count' in meta and meta['vote_count']:
            _meta['votes'] = meta['vote_count']
        if 'genres' in meta and meta['genres']:
            for genre in meta['genres']:
                if _meta['genre'] == '':
                    _meta['genre'] += genre['name']
                else:
                    _meta['genre'] += ' / ' + genre['name']
        elif 'genre_ids' in meta and meta['genre_ids']:
            genres = self.getGenresFromIDs(meta['genre_ids'], media_type)
            for genre in genres:
                if _meta['genre'] == '':
                    _meta['genre'] += genre
                else:
                    _meta['genre'] += ' / ' + genre
        if 'production_companies' in meta and meta['production_companies']:
            _meta['studio'] = ''
            for studio in meta['production_companies']:
                if _meta['studio'] == '':
                    _meta['studio'] += studio['name']
                else:
                    _meta['studio'] += ' / ' + studio['name']
        if 'credits' in meta and meta['credits']:
            strmeta = str(meta['credits'])
            listCredits = ast.literal_eval(strmeta)
            casts = listCredits['cast']
            crews = []
            if len(casts) > 0:
                licast = []
                if 'crew' in listCredits:
                    crews = listCredits['crew']
                if len(crews) > 0:
                    _meta['credits'] = "{'cast': " + str(casts) + ", 'crew': " + str(crews) + "}"
                    for cast in casts:
                        licast.append((cast['name'], cast['character'],
                                       (self.poster + str(cast['profile_path'])) if cast.get('profile_path') else '',
                                       str(cast['id'])))
                    _meta['cast'] = licast
                else:
                    _meta['credits'] = "{'cast': " + str(casts) + '}'
            if len(crews) > 0:
                # Nur Namen mit Kodis Trenner " / " (TMDB nennt die Jobs nur englisch). Regie = jeder mit Job Director,
                # Drehbuch = die Abteilung Writing, eine Person mit zwei Drehbuch-Jobs (Screenplay und Story) einmal;
                # Produzenten gehoeren nicht zum Drehbuch.
                aDirectors = []
                aWriters = []
                for crew in crews:
                    if crew['job'] == 'Director':
                        if crew['name'] not in aDirectors:
                            aDirectors.append(crew['name'])
                    elif crew['department'] == 'Writing' and crew['name'] not in aWriters:
                        aWriters.append(crew['name'])
                if aDirectors:
                    _meta['director'] = ' / '.join(aDirectors)
                _meta['writer'] = ' / '.join(aWriters)
        if 'trailers' in meta and meta['trailers']:
            if 'youtube' in meta['trailers']:
                trailers = ''
                for t in meta['trailers']['youtube']:
                    if t['type'] == 'Trailer':
                        trailers = self.URL_TRAILER % t['source']
                if trailers:
                    _meta['trailer'] = trailers
        elif 'videos' in meta and meta['videos']:
            if 'results' in meta['videos']:
                trailers = ''
                for t in meta['videos']['results']:
                    if t['type'] == 'Trailer' and t['site'] == 'YouTube':
                        trailers = self.URL_TRAILER % t['key']
                if trailers:
                    _meta['trailer'] = trailers
        return _meta
