# -*- coding: utf-8 -*-
# Python 3

import re
import sys

from urllib.parse import parse_qsl, urlsplit, urlencode

# Platzhalter fuer die Domain der eigenen Seite in Plugin-Adressen: Kodi fuehrt Gesehen-Haken, Fortsetzen-Punkt und
# Favorit je Adresse, so ueberstehen sie einen Domainwechsel der Seite. Die Endung .invalid loest nie auf.
DOMAIN_TOKEN = 'xstream.invalid'
_RE_URL_HOST = re.compile(r'(https?://)([a-z0-9.-]+(?::[0-9]+)?)', re.I)


def _base(sDomain):
    sDomain = (sDomain or '').strip().lower()
    return sDomain[4:] if sDomain.startswith('www.') else sDomain


def siteDomain(sSite, bLoad=True):
    """Aktuelle Domain einer Seite (DOMAIN ihres Site-Files), '' wenn sSite keine Seite ist.
    bLoad=False nimmt nur eine schon geladene Seite."""
    oSite = None
    if sSite and bLoad:
        from resources.lib.handler.pluginHandler import loadSite
        try:
            oSite = loadSite(sSite)
        except Exception as e:
            # kein Site-File zum Namen aus der Adresse: die Werte behalten den Platzhalter, der Aufruf scheitert wie bisher
            from resources.lib.logger import logger
            logger.info('Seite "%s" fuer die Domain nicht geladen: %s' % (sSite, e))
            oSite = None
    elif sSite:
        oSite = sys.modules.get(sSite)
    sDomain = getattr(oSite, 'DOMAIN', '')
    return sDomain if isinstance(sDomain, str) else ''


def neutralDomain(sValue, sDomain):
    """In jeder Adresse des Werts die Domain der Seite (auch mit www. oder Subdomain davor) durch DOMAIN_TOKEN ersetzen."""
    sBase = _base(sDomain)
    if not sBase or not isinstance(sValue, str) or '://' not in sValue:
        return sValue

    def ersetze(m):
        sHost = m.group(2)
        if sHost.lower() == sBase:
            return m.group(1) + DOMAIN_TOKEN
        if sHost.lower().endswith('.' + sBase):
            return m.group(1) + sHost[:-len(sBase)] + DOMAIN_TOKEN
        return m.group(0)
    return _RE_URL_HOST.sub(ersetze, sValue)


class ParameterHandler:
    # True, solange eine Sammelsuche (globale Suche, Weitere Quellen) die Seiten durchsucht: ein neuer ParameterHandler
    # beginnt dann leer, sonst truege jeder Treffer die Parameter des Aufrufs (Bild, searchTitle, TMDB-Werte) bis zur
    # Folge. Klassenattribut, weil die Suchen in eigenen Threads laufen; gesetzt in xstream.py.
    _ignoreCall = False

    def __init__(self):
        params = dict()
        if not ParameterHandler._ignoreCall and len(sys.argv) >= 3 and len(sys.argv[2]) > 0:
            params = dict(parse_qsl(urlsplit(sys.argv[2]).query))
            if any(DOMAIN_TOKEN in v for v in params.values()):
                # die Seite bekommt ihre Adressen mit der Domain, die sie jetzt hat
                sBase = _base(siteDomain(params.get('site', '')))
                if sBase:
                    params = {k: v.replace(DOMAIN_TOKEN, sBase) for k, v in params.items()}
        self.__params = params
        # Namen, die aus dem Aufruf stammen und seither nicht gesetzt wurden (siehe inherited)
        self.__inherited = set(params)

    def getAllParameters(self):
        return self.__params

    def getValue(self, paramName):
        # returns value of one parameter as string, if parameter does not exists "False" is returned
        if self.exist(paramName):
            return self.__params[paramName]
        return False

    def exist(self, paramName):
        return paramName in self.__params

    def setParam(self, paramName, paramValue):
        # set the value of the parameter with the name "paramName" to "paramValue"
        # if there is no such parameter, the parameter is created
        paramValue = str(paramValue)
        self.__params.update({paramName: paramValue})
        self.__inherited.discard(paramName)

    def inherited(self):
        """Namen der Parameter, die unveraendert aus dem Aufruf stammen — die Seite hat sie nicht gesetzt.

        Am Wert laesst sich Geerbtes nicht erkennen, deshalb wird gemerkt, was gesetzt wurde; gui.py laesst das Geerbte
        bei Film- und Serien-Eintraegen weg (__createItemUrl).
        """
        return set(k for k in self.__inherited if k in self.__params)

    def copy(self, without=()):
        """Kopie mit denselben Parametern, ohne die Namen in without; was geerbt ist, bleibt als geerbt gemerkt."""
        return ParameterHandler.from_dict({k: v for k, v in self.__params.items() if k not in without}, self.__inherited)

    def to_dict(self):
        """Serialize parameters to a plain dict for caching."""
        return dict(self.__params)

    @classmethod
    def from_dict(cls, data, inherited=()):
        """Reconstruct a ParameterHandler from a cached dict (inherited: Namen, die als geerbt gelten, siehe inherited)."""
        obj = cls.__new__(cls)
        obj.__params = dict(data) if data else {}
        obj.__inherited = set(k for k in inherited if k in obj.__params)
        return obj

    def getParameterAsUri(self):
        # Die Werte gehen unveraendert in die Adresse (urlencode) und kommen ueber parse_qsl genauso wieder
        # heraus — kein unquote_plus, sonst wird '+' zum Leerzeichen und '%XX' aufgeloest. Sites, die Adressen erst
        # vor dem Abruf kodieren, bleiben richtig.
        outParams = dict()
        if 'params' in self.__params:
            del self.__params['params']
        if 'function' in self.__params:
            del self.__params['function']
        if 'title' in self.__params:
            del self.__params['title']
        if 'site' in self.__params:
            del self.__params['site']

        if len(self.__params) > 0:
            for param in self.__params:
                if len(self.__params[param]) < 1:
                    continue
                outParams[param] = self.__params[param]
            return urlencode(outParams)
        return 'params=0'
