#!/usr/bin/env python3
"""
量化趋势预测系统 — Native macOS Application Launcher
使用 PyObjC WebKit 创建原生窗口，内嵌 Flask 后端
"""

import sys
import os
import json
import threading
import logging
import time
import signal
from pathlib import Path

logging.basicConfig(level=logging.INFO, format='[App] %(message)s')
logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).parent.parent  # quant_app/
sys.path.insert(0, str(APP_DIR / 'python'))

from app_server import app as flask_app, DATA_DIR

# ── Flask Runner ──
flask_port = 58126
flask_ready = threading.Event()

def run_flask():
    global flask_port
    # Find free port
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    flask_port = sock.getsockname()[1]
    sock.close()

    logger.info(f'Starting Flask on 127.0.0.1:{flask_port}')
    flask_ready.set()
    flask_app.run(host='127.0.0.1', port=flask_port, debug=False, use_reloader=False)


# ── Native macOS Window ──
def create_native_window():
    """Create a native macOS window with WKWebView"""
    from Cocoa import (
        NSApplication, NSWindow, NSWindowStyleMask, NSBackingStoreBuffered,
        NSApplicationActivationPolicyRegular, NSMenu, NSMenuItem, NSObject,
        NSScreen, NSApp, NSEvent, NSApplicationDelegate,
    )
    from WebKit import WKWebView, WKWebViewConfiguration, WKPreferences
    from Foundation import NSURL, NSURLRequest, NSRect, NSSize, NSMakeRect
    
    # Ensure we're in the main thread
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    
    # Create app delegate
    class AppDelegate(NSObject):
        def applicationShouldTerminateAfterLastWindowClosed_(self, sender):
            return True
    
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    
    # Get screen size
    screen = NSScreen.mainScreen()
    screen_frame = screen.visibleFrame()
    screen_width = screen_frame.size.width
    screen_height = screen_frame.size.height
    
    # Window size
    win_width = min(1440, screen_width * 0.85)
    win_height = min(900, screen_height * 0.85)
    
    # Center window
    win_x = (screen_width - win_width) / 2
    win_y = (screen_height - win_height) / 2
    
    # Window style
    style_mask = (
        NSWindowStyleMask.Titled
        | NSWindowStyleMask.Closable
        | NSWindowStyleMask.Miniaturizable
        | NSWindowStyleMask.Resizable
        | NSWindowStyleMask.FullSizeContentView
    )
    
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(win_x, win_y, win_width, win_height),
        style_mask,
        NSBackingStoreBuffered,
        False
    )
    
    window.setTitle_('max_quant')
    window.setTitlebarAppearsTransparent_(True)
    window.setAppearance_(None)  # Use system appearance (supports dark mode)
    window.setMinSize_(NSSize(1000, 650))
    
    # Make title bar vibrantly dark
    window.titlebarAppearsTransparent = True
    window.backgroundColor_ = None  # This won't work directly, need NSColor
    
    # Create WKWebView
    config = WKWebViewConfiguration.alloc().init()
    prefs = WKPreferences.alloc().init()
    prefs.setValue_forKey_(True, "developerExtrasEnabled")
    config.setPreferences_(prefs)
    
    webview = WKWebView.alloc().initWithFrame_configuration_(
        NSMakeRect(0, 0, win_width, win_height),
        config
    )
    
    # Enable inspection
    webview.configuration().preferences().setValue_forKey_(True, "developerExtrasEnabled")
    
    window.setContentView_(webview)
    window.makeKeyAndOrderFront_(None)
    
    # Load the dashboard URL
    url = NSURL.URLWithString_(f'http://127.0.0.1:{flask_port}/dashboard.html')
    request = NSURLRequest.requestWithURL_(url)
    webview.loadRequest_(request)
    
    logger.info(f'Loading dashboard from http://127.0.0.1:{flask_port}/dashboard.html')
    
    # Create menu
    main_menu = NSMenu.alloc().init()
    
    # App menu
    app_menu = NSMenu.alloc().init()
    app_menu.addItemWithTitle_action_keyEquivalent_('关于 max_quant', 'orderFrontStandardAboutPanel:', '')
    app_menu.addItem_(NSMenuItem.separatorItem())
    
    quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_('退出', 'terminate:', 'q')
    app_menu.addItem_(quit_item)
    
    app_menu_item = NSMenuItem.alloc().init()
    app_menu_item.setSubmenu_(app_menu)
    main_menu.addItem_(app_menu_item)
    
    # View menu
    view_menu = NSMenu.alloc().initWithTitle_('View')
    reload_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_('刷新数据', 'reload:', 'r')
    view_menu.addItem_(reload_item)
    
    view_menu_item = NSMenuItem.alloc().init()
    view_menu_item.setSubmenu_(view_menu)
    main_menu.addItem_(view_menu_item)
    
    app.setMainMenu_(main_menu)
    
    # Prevent dock icon bouncing
    app.activateIgnoringOtherApps_(True)
    
    return app, window, webview


# ── Main ──
def main():
    # Start Flask in background thread
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    
    # Wait for Flask to be ready
    flask_ready.wait(timeout=5)
    time.sleep(2)  # Give Flask a moment to fully start
    
    logger.info('Creating native macOS window...')
    app, window, webview = create_native_window()
    
    # Run the Cocoa event loop
    from Cocoa import NSApplicationMain
    try:
        app.run()
    except KeyboardInterrupt:
        logger.info('Shutting down...')


if __name__ == '__main__':
    main()
