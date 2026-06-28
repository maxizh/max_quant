#!/usr/bin/env python3
"""
量化趋势预测系统 — Native macOS Window Launcher
Uses PyObjC WebKit to create a native window embedding the Flask dashboard.
Called by the shell script in the .app bundle.
"""

import sys
import os
import threading
import time
import signal
import logging
import socket
from pathlib import Path

logging.basicConfig(level=logging.INFO, format='[App] %(message)s')
logger = logging.getLogger(__name__)

# Determine app root from this file's location
# Inside .app: Contents/Resources/python/native_launcher.py
LAUNCHER_DIR = Path(__file__).parent  # python/
RESOURCES_DIR = LAUNCHER_DIR.parent   # Resources/
CONTENTS_DIR = RESOURCES_DIR.parent   # Contents/

sys.path.insert(0, str(LAUNCHER_DIR))

from app_server import app as flask_app

# ── Flask Thread ──
flask_port = 0
flask_ready = threading.Event()


def find_free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def run_flask():
    global flask_port
    flask_port = find_free_port()
    logger.info(f'Flask starting on 127.0.0.1:{flask_port}')
    flask_ready.set()
    try:
        flask_app.run(host='127.0.0.1', port=flask_port, debug=False, use_reloader=False, threaded=True)
    except Exception as e:
        logger.error(f'Flask error: {e}')


# ── Native macOS Window ──
def create_window():
    from Cocoa import (
        NSApplication, NSWindow, NSBackingStoreBuffered,
        NSApplicationActivationPolicyRegular, NSMenu, NSMenuItem, NSObject,
        NSScreen, NSApp, NSColor,
    )
    from WebKit import WKWebView, WKWebViewConfiguration, WKPreferences
    from Foundation import NSURL, NSURLRequest, NSSize, NSMakeRect

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)

    class AppDelegate(NSObject):
        def applicationShouldTerminateAfterLastWindowClosed_(self, sender):
            return True

        def applicationWillTerminate_(self, notification):
            logger.info('App terminating')

    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)

    # Window sizing
    screen = NSScreen.mainScreen()
    frame = screen.visibleFrame()
    ww = min(1440, frame.size.width * 0.88)
    wh = min(900, frame.size.height * 0.88)
    wx = (frame.size.width - ww) / 2
    wy = (frame.size.height - wh) / 2

    # Window style mask (integer constants — PyObjC NewType doesn't expose .Titled etc.)
    # NSWindowStyleMaskTitled=1, Closable=2, Miniaturizable=4, Resizable=8, FullSizeContentView=32768
    style = 1 | 2 | 4 | 8 | 32768

    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(wx, wy, ww, wh), style, NSBackingStoreBuffered, False
    )
    window.setTitle_('max_quant')
    window.setTitlebarAppearsTransparent_(True)
    window.setMinSize_(NSSize(1000, 650))
    window.setBackgroundColor_(
        NSColor.colorWithRed_green_blue_alpha_(0.051, 0.067, 0.09, 1.0)
    )

    # WebView
    config = WKWebViewConfiguration.alloc().init()
    prefs = WKPreferences.alloc().init()
    prefs.setValue_forKey_(True, "developerExtrasEnabled")
    config.setPreferences_(prefs)

    webview = WKWebView.alloc().initWithFrame_configuration_(
        NSMakeRect(0, 0, ww, wh), config
    )

    window.setContentView_(webview)
    window.makeKeyAndOrderFront_(None)

    # Load dashboard
    url_str = f'http://127.0.0.1:{flask_port}/'
    logger.info(f'Loading dashboard: {url_str}')
    url = NSURL.URLWithString_(url_str)
    req = NSURLRequest.requestWithURL_(url)
    webview.loadRequest_(req)

    # Menu bar
    main_menu = NSMenu.alloc().init()

    app_menu = NSMenu.alloc().init()
    app_menu.addItemWithTitle_action_keyEquivalent_(
        '关于 max_quant', 'orderFrontStandardAboutPanel:', ''
    )
    app_menu.addItem_(NSMenuItem.separatorItem())
    quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        '退出', 'terminate:', 'q'
    )
    app_menu.addItem_(quit_item)

    app_menu_item = NSMenuItem.alloc().init()
    app_menu_item.setSubmenu_(app_menu)
    main_menu.addItem_(app_menu_item)

    view_menu = NSMenu.alloc().initWithTitle_('View')
    reload = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        '刷新数据', 'reload:', 'r'
    )
    view_menu.addItem_(reload)
    view_menu_item = NSMenuItem.alloc().init()
    view_menu_item.setSubmenu_(view_menu)
    main_menu.addItem_(view_menu_item)

    NSApp.setMainMenu_(main_menu)
    NSApp.activateIgnoringOtherApps_(True)

    try:
        NSApp.run()
    except KeyboardInterrupt:
        pass


# ── Main ──
def main():
    signal.signal(signal.SIGTERM, lambda s, f: os._exit(0))
    signal.signal(signal.SIGINT, lambda s, f: os._exit(0))

    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    flask_ready.wait(timeout=10)
    time.sleep(1.5)

    logger.info('Creating native window...')
    create_window()


if __name__ == '__main__':
    main()
