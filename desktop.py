"""Logger as a desktop app: a native window around the same local web page.

The page is served on a random port of this computer only, and every request
needs a secret made up at launch, so nothing else on the machine (or a website
open in a browser) can read the journal through it.

    python desktop.py                       run it
    python desktop.py --self-test out.json  drive a real window with a throwaway journal
"""
import base64
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import traceback

APP_ID = 'com.sephoniastudios.logger'


def data_dir():
    """Where journals live on this system.  Never inside the app itself, so
    replacing or deleting the app leaves the journal alone."""
    if os.environ.get('LOGGER_DATA_DIR'):
        return os.path.abspath(os.environ['LOGGER_DATA_DIR'])
    if sys.platform == 'darwin':
        return os.path.expanduser('~/Library/Application Support/Logger')
    if sys.platform == 'win32':
        return os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), 'Logger')
    return os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'logger')


def alert(text):
    """A plain system message, for when there is no window to show it in."""
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, 'Logger', 0x40)
    elif sys.platform == 'darwin':
        from AppKit import NSAlert, NSApplication
        NSApplication.sharedApplication()
        box = NSAlert.alloc().init()
        box.setMessageText_('Logger')
        box.setInformativeText_(text)
        box.runModal()
    else:
        print(text, file=sys.stderr)


def only_instance(folder):
    """Hold a lock for as long as Logger runs; None if another copy has it."""
    handle = open(os.path.join(folder, 'logger.lock'), 'a+')
    try:
        if sys.platform == 'win32':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


class Bridge:
    """What the page may ask the window to do: save a file, and quit."""

    def __init__(self, logger):
        self._logger = logger
        self._window = None
        self._may_close = False

    def _ask(self, name):
        import webview
        got = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name)
        return (got if isinstance(got, str) else got[0]) if got else None

    def _write(self, name, write):
        """Ask where, then write beside the target and swap it in, so a full
        disk can't leave half a backup under the chosen name."""
        try:
            path = self._ask(name)
            if not path:
                return {}
            part = path + '.part'
            try:
                write(part)
                os.replace(part, path)
            finally:
                if os.path.exists(part):
                    os.remove(part)
            return {'path': path}
        except Exception as e:
            return {'error': f'Nothing was saved: {getattr(e, "strerror", None) or e}'}

    def save(self, kind):
        if kind not in ('backup', 'csv'):
            return {'error': 'Unknown kind of file.'}
        return self._write(self._logger.default_filename(kind), lambda p: self._logger.write_download(kind, p))

    def save_image(self, name, url):
        def write(p):
            with open(p, 'wb') as f:
                f.write(base64.b64decode(url.partition(',')[2], validate=True))
        return self._write(os.path.basename(str(name)), write)

    def quit(self):
        self._may_close = True
        # From another thread: destroying the window while it waits for this
        # call to return would lock up.
        threading.Thread(target=self._window.destroy, daemon=True).start()

    def _on_closing(self):
        """Give the page a chance to save the last few keystrokes first."""
        if self._may_close:
            return True

        def ask_page():
            alive = threading.Event()

            def ask():
                try:
                    if self._window.evaluate_js('window.LoggerQuit ? (LoggerQuit(), 1) : 0'):
                        alive.set()
                except Exception:
                    pass
            threading.Thread(target=ask, daemon=True).start()
            if not alive.wait(3):         # the page is gone or stuck: just close
                self.quit()
        threading.Thread(target=ask_page, daemon=True).start()
        return False


def window_size(folder, new=None):
    path = os.path.join(folder, 'window.json')
    try:
        if new:
            with open(path, 'w') as f:
                json.dump(new, f)
        with open(path) as f:
            w, h = (int(v) for v in json.load(f))
        return min(max(w, 820), 5000), min(max(h, 560), 4000)
    except (OSError, ValueError, TypeError):
        return 1280, 860


def run(report=None):
    folder = data_dir()
    os.makedirs(folder, exist_ok=True)
    lock = only_instance(folder)
    if not lock:
        alert('Logger is already open.')
        return 0
    os.environ['LOGGER_DB'] = os.path.join(folder, 'logger.db')      # app.py reads this on import

    import webview
    from werkzeug.serving import WSGIRequestHandler, make_server

    import app as logger

    class Quiet(WSGIRequestHandler):
        def log(self, *args):
            pass

    logger.app.config.update(DESKTOP=True, TOKEN=secrets.token_urlsafe(32))
    logger.startup()
    server = make_server('127.0.0.1', 0, logger.app, threaded=True, request_handler=Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    bridge = Bridge(logger)
    w, h = window_size(folder)
    window = webview.create_window(
        'Logger', f'http://127.0.0.1:{server.server_port}/?k={logger.app.config["TOKEN"]}',
        width=w, height=h, min_size=(820, 560), background_color='#F3EEE4', js_api=bridge, text_select=True)
    bridge._window = window
    window.events.closing += bridge._on_closing
    window.events.resized += lambda *size: setattr(bridge, '_size', size)

    outcome = {}

    def started():
        if sys.platform == 'win32' and webview.renderer != 'edgechromium':
            alert('Logger needs the Microsoft Edge WebView2 runtime, which is part of Windows 11 and up-to-date '
                  'Windows 10.\n\nInstall it from https://developer.microsoft.com/microsoft-edge/webview2/ and open '
                  'Logger again.')
            outcome['error'] = 'WebView2 is missing'
            bridge.quit()
        elif report:
            try:
                outcome.update(self_test(window, bridge, logger, folder))
            except Exception:
                outcome['error'] = traceback.format_exc()
            bridge.quit()

    webview.start(started, private_mode=True, **({'gui': 'edgechromium'} if sys.platform == 'win32' else {}))
    if getattr(bridge, '_size', None):
        window_size(folder, [int(v) for v in bridge._size[-2:]])
    logger.end_demo()
    server.shutdown()
    lock.close()
    if report:
        outcome['ok'] = bool(outcome.get('checks')) and 'error' not in outcome and all(outcome['checks'].values())
        with open(report, 'w', encoding='utf-8') as f:
            json.dump(outcome, f, indent=1)
        return 0 if outcome['ok'] else 1
    return 0


# Run inside the page.  Uses the real editor and views, then reports.
_SELF_TEST_JS = r"""
(async () => {
  const c = {}, nap = ms => new Promise(r => setTimeout(r, ms)), errors = [];
  window.addEventListener('error', e => errors.push(e.message));
  for (let i = 0; i < 60 && !App._day; i++) await nap(100);
  c.opens_on_today = App._day?.date === App.today();
  c.native_bridge = !!window.pywebview?.api?.save;
  await document.fonts.ready;
  c.fonts = document.fonts.check('16px Lora') && document.fonts.check('16px Raleway');
  const box = document.querySelector('.add-input');
  box.value = 'Reading 45m - self test'; box.dispatchEvent(new Event('input', { bubbles: true }));
  await App._day.pick(0);
  c.logs_an_activity = App._day.log.length === 1 && App._day.log[0].minutes === 45;
  const log = document.querySelector('.ae-log');
  log.value = 'Written by the self test.'; log.dispatchEvent(new Event('input', { bubbles: true }));
  c.saves = await App.flush();
  for (const v of ['month', 'year', 'patterns', 'rings', 'map', 'activities', 'phases', 'settings', 'timeline']) {
    await App.setViewMode(v); await nap(150);
    c['view_' + v] = App._viewMode === v && document.getElementById('view-' + v).innerText.length > 5;
  }
  await App.setViewMode('map'); await nap(900);
  c.map_offline = !!window.L && document.querySelectorAll('.mp-land').length > 0;
  c.no_script_errors = !errors.length && !document.querySelector('.toast.err');
  return { checks: c, errors, engine: navigator.userAgent };
})()
"""


def self_test(window, bridge, logger, folder):
    """Prove this build works end to end.  Only ever run with LOGGER_DATA_DIR
    pointing somewhere disposable."""
    import urllib.error
    import urllib.request
    import zipfile
    window.events.loaded.wait(30)
    time.sleep(.5)
    done, box = threading.Event(), {}
    window.evaluate_js(_SELF_TEST_JS, lambda r: (box.update(r or {}), done.set()))
    if not done.wait(60):
        return {'error': 'the page did not answer', 'renderer': getattr(__import__('webview'), 'renderer', None)}
    checks = box['checks']
    with logger.db() as conn:
        checks['stored_on_disk'] = conn.execute('SELECT log FROM entries').fetchone()[0] == 'Written by the self test.'
    for kind, member in (('backup', 'logger.db'), ('csv', 'days.csv')):
        path = os.path.join(folder, f'self-test-{kind}.zip')
        bridge._ask = lambda name, path=path: path
        ok = bridge.save(kind).get('path') == path
        with zipfile.ZipFile(path) as z:
            checks[f'saves_{kind}'] = ok and member in z.namelist() and z.testzip() is None
    try:
        urllib.request.urlopen(window.get_current_url().partition('?')[0], timeout=5)
        checks['refuses_strangers'] = False
    except urllib.error.HTTPError as e:
        checks['refuses_strangers'] = e.code == 403
    return {**box, 'version': logger.APP_VERSION, 'python': sys.version.split()[0], 'frozen': bool(getattr(sys, 'frozen', False))}


def main():
    report = None
    if '--self-test' in sys.argv:
        report = os.path.abspath(sys.argv[sys.argv.index('--self-test') + 1])
        os.environ['LOGGER_DATA_DIR'] = tempfile.mkdtemp(prefix='logger-self-test-')
    try:
        return run(report)
    except Exception as e:
        # A windowed app has nowhere to print, so leave a trace beside the journal.
        details = traceback.format_exc()
        try:
            with open(os.path.join(data_dir(), 'last-error.txt'), 'w', encoding='utf-8') as f:
                f.write(details)
        except OSError:
            pass
        if report:
            with open(report, 'w', encoding='utf-8') as f:
                json.dump({'ok': False, 'error': details}, f, indent=1)
            return 1
        alert(f'Logger could not start: {e}\n\nYour journal has not been changed. It is in {data_dir()}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
