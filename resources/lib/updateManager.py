# -*- coding: utf-8 -*-
# Python 3

import os
import json
import base64
import zipfile

from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from resources.lib.config import cConfig
from resources.lib.handler.requestHandler import cRequestHandler, _sslContext  # userAgent(), certifi-Kontext fuer GitHub
from resources.lib.tools import infoDialog
from resources.lib.logger import logger
from xbmc import executebuiltin
from xbmcvfs import translatePath


def resolverUpdate():
    # Master-Branch von https://github.com/Gujal00/ResolveURL (branch unten)
    username = 'Gujal00'
    resolve_dir = 'ResolveURL'
    resolve_id = 'script.module.resolveurl'
    branch = 'master'
    token = ''

    try:
        return UpdateResolve(username, resolve_dir, resolve_id, branch, token)
    except Exception as e:
        logger.error('Exception Raised: %s' % str(e))
        return False


def UpdateResolve(username, resolve_dir, resolve_id, branch, token):
    REMOTE_PLUGIN_COMMITS = "https://api.github.com/repos/%s/%s/commits/%s" % (username, resolve_dir, branch)
    REMOTE_PLUGIN_DOWNLOADS = "https://api.github.com/repos/%s/%s/zipball/%s" % (username, resolve_dir, branch)
    INSTALL_PATH = translatePath(os.path.join('special://home/addons/', '%s') % resolve_id)

    auth = 'Basic ' + base64.b64encode(('%s:%s' % (username, token)).encode('latin1')).decode('ascii')
    logger.info('%s: - Search for updates.' % resolve_id)
    try:
        ADDON_DIR = translatePath(os.path.join('special://userdata/addon_data/', '%s') % resolve_id)
        LOCAL_PLUGIN_VERSION = os.path.join(ADDON_DIR, "update_sha")
        LOCAL_FILE_NAME_PLUGIN = os.path.join(ADDON_DIR, 'update-' + resolve_id + '.zip')
        if not os.path.exists(ADDON_DIR): os.mkdir(ADDON_DIR)

        commitXML = _getXmlString(REMOTE_PLUGIN_COMMITS, auth)
        if commitXML:
            # Direkter Install: ZIP wird in doUpdate() direkt nach INSTALL_PATH entpackt.
            # Kein Packages-Umweg + kein make_archive/unpack_archive Roundtrip mehr.
            isTrue = commitUpdate(commitXML, LOCAL_PLUGIN_VERSION, REMOTE_PLUGIN_DOWNLOADS, INSTALL_PATH, resolve_id, LOCAL_FILE_NAME_PLUGIN, auth)

            if isTrue is True:
                logger.info('%s: - update completed.' % resolve_id)
                return True
            elif isTrue is None:
                logger.info('%s: - no update available.' % resolve_id)
                return None

        logger.error('%s: - Error updating!' % resolve_id)
        return False
    except:
        logger.error('%s: - Error updating!' % resolve_id)
        return False

def commitUpdate(onlineFile, offlineFile, downloadLink, LocalDir, plugin_id, localFileName, auth):
    try:
        jsData = json.loads(onlineFile)
        if not os.path.exists(offlineFile) or open(offlineFile).read() != jsData['sha']:
            logger.info('%s: - Start updating!' % plugin_id)
            isTrue = doUpdate(LocalDir, downloadLink, plugin_id, localFileName, auth)
            if isTrue is True:
                try:
                    open(offlineFile, 'w').write(jsData['sha'])
                    return True
                except:
                    return False
            else:
                return False
        else:
            return None
    except Exception:
        os.remove(offlineFile)
        logger.info('RateLimit reached')
        return False


class _Weiterleitung(HTTPRedirectHandler):
    # 308 wie 307: urllib folgt dem Code erst ab Python 3.11, Kodi 21 bringt unter Windows und Xbox Python 3.8 mit
    http_error_308 = HTTPRedirectHandler.http_error_302

    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return HTTPRedirectHandler.redirect_request(self, req, fp, 307 if code == 308 else code, msg, hdrs, newurl)


def _githubGet(url, auth, timeout):
    """GET an GitHub: (Status, Rumpf), auch bei einem Fehlerstatus. Den Login bekommt nur der erste Abruf, nicht die
    Weiterleitung des zipball zum Download-Host; Zertifikate aus certifi."""
    req = Request(url, headers={'User-Agent': cRequestHandler.userAgent()})
    req.add_unredirected_header('Authorization', auth)
    try:
        with build_opener(HTTPSHandler(context=_sslContext(True)), _Weiterleitung()).open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except HTTPError as e:
        return e.code, e.read()


def doUpdate(LocalDir, REMOTE_PATH, Title, localFileName, auth):
    try:
        status, content = _githubGet(REMOTE_PATH, auth, 8)
        if status == 200:
            open(localFileName, "wb").write(content)
        else:
            return False
        updateFile = zipfile.ZipFile(localFileName)
        _written = 0
        _skipped = 0
        for index, n in enumerate(updateFile.namelist()):
            if n[-1] != "/":
                # Zipball enthaelt mehrere Addons nebeneinander unter dem GitHub-Wrapper.
                # Nur Dateien im Title-Ordner (script.module.resolveurl) uebernehmen und
                # ab DORT schneiden -> Dateien landen direkt in LocalDir (keine Verschachtelung).
                parts = n.split("/")
                if Title not in parts:
                    _skipped += 1
                    continue  # Fremd-Addon (.xxx, smr_link_tester) oder Repo-Root -> ignorieren
                dest = os.path.join(LocalDir, "/".join(parts[parts.index(Title) + 1:]))
                # Mit Trenner pruefen: ohne ihn gilt ein Nachbarordner mit gleichem Namensanfang
                # (script.module.resolveurl-x ueber '..') als innen
                if not os.path.abspath(dest).startswith(os.path.abspath(LocalDir) + os.sep):
                    _skipped += 1
                    continue  # skip entries that escape target directory
                destdir = os.path.dirname(dest)
                if not os.path.isdir(destdir):
                    os.makedirs(destdir)
                data = updateFile.read(n)
                if os.path.exists(dest):
                    os.remove(dest)
                f = open(dest, 'wb')
                f.write(data)
                f.close()
                _written += 1
        updateFile.close()
        logger.info('doUpdate: %s Dateien geschrieben, %s uebersprungen' % (_written, _skipped))
        os.remove(localFileName)
        executebuiltin("UpdateLocalAddons()")
        return True
    except Exception as e:
        logger.info('doUpdate not possible: %s' % str(e))
        return False


def _getXmlString(xml_url, auth):
    try:
        xmlString = _githubGet(xml_url, auth, 4)[1]
        if "sha" in json.loads(xmlString):
            return xmlString
        else:
            logger.info('Update-URL incorrect or bad credentials')
    except Exception as e:
        logger.error(str(e))


def manualResolverUpdate():
    try:
        # SHA löschen → erzwingt frischen Download
        sha_path = os.path.join(translatePath('special://userdata/addon_data/script.module.resolveurl'), 'update_sha')
        if os.path.exists(sha_path): os.remove(sha_path)
        status = resolverUpdate()
        if status == True:  infoDialog(cConfig().getLocalizedString(30116), sound=False, icon='INFO', time=6000)
        if status == False: infoDialog(cConfig().getLocalizedString(30117), sound=True, icon='ERROR')
        if status == None:  infoDialog(cConfig().getLocalizedString(30118), sound=False, icon='INFO', time=6000)
    except Exception as e:
        logger.error(str(e))
