const { app, BrowserWindow, Menu, Tray, nativeImage, dialog, shell, ipcMain } = require('electron');
const path = require('path');
const { spawn } = require('child_process');
const net = require('net');

// ── State ──
let mainWindow = null;
let tray = null;
let pythonProcess = null;
let flaskPort = 58126;
let isQuitting = false;

// ── Python Backend Management ──
function getPythonPath() {
  // Priority: managed Python 3.13 > system Python 3.9
  const managedPython = '/Users/maxwork/.workbuddy/binaries/python/envs/default/bin/python3';
  const systemPython = '/usr/bin/python3';
  const fs = require('fs');
  if (fs.existsSync(managedPython)) return managedPython;
  if (fs.existsSync(systemPython)) return systemPython;
  return 'python3';
}

function findFreePort(startPort = 58126) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.listen(startPort, '127.0.0.1', () => {
      const port = server.address().port;
      server.close(() => resolve(port));
    });
    server.on('error', () => resolve(findFreePort(startPort + 1)));
  });
}

async function startPythonBackend() {
  flaskPort = await findFreePort(58126);
  const python = getPythonPath();
  const serverScript = path.join(__dirname, 'python', 'app_server.py');
  
  console.log(`[Main] Starting Python backend: ${python} ${serverScript}`);
  console.log(`[Main] Flask port: ${flaskPort}`);
  
  pythonProcess = spawn(python, [serverScript, '--port', String(flaskPort)], {
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
      FLASK_PORT: String(flaskPort),
    },
    cwd: path.join(__dirname, 'python'),
  });

  pythonProcess.stdout.on('data', (data) => {
    console.log(`[Python] ${data.toString().trim()}`);
  });

  pythonProcess.stderr.on('data', (data) => {
    console.error(`[Python ERR] ${data.toString().trim()}`);
  });

  pythonProcess.on('close', (code) => {
    console.log(`[Python] Process exited with code ${code}`);
    if (!isQuitting) {
      console.log('[Main] Restarting Python backend in 3s...');
      setTimeout(startPythonBackend, 3000);
    }
  });

  // Wait for Flask to be ready
  return waitForFlask();
}

function waitForFlask(maxAttempts = 30) {
  return new Promise((resolve, reject) => {
    let attempts = 0;
    const check = () => {
      attempts++;
      const http = require('http');
      const req = http.get(`http://127.0.0.1:${flaskPort}/api/health`, (res) => {
        if (res.statusCode === 200) {
          console.log(`[Main] Flask ready on port ${flaskPort}`);
          resolve(true);
        } else {
          retry();
        }
      });
      req.on('error', () => retry());
      req.setTimeout(1000, () => { req.destroy(); retry(); });
    };
    const retry = () => {
      if (attempts >= maxAttempts) reject(new Error('Flask startup timeout'));
      else setTimeout(check, 1000);
    };
    check();
  });
}

// ── Window ──
function createWindow() {
  const { screen } = require('electron');
  const primaryDisplay = screen.getPrimaryDisplay();
  const { width, height } = primaryDisplay.workAreaSize;

  mainWindow = new BrowserWindow({
    width: Math.min(1440, width),
    height: Math.min(900, height),
    minWidth: 1100,
    minHeight: 700,
    title: 'max_quant',
    backgroundColor: '#0d1117',
    darkTheme: true,
    titleBarStyle: 'hiddenInset',
    trafficLightPosition: { x: 15, y: 15 },
    vibrancy: 'under-window',
    visualEffectState: 'active',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
    show: false,
  });

  mainWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));

  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
    // Send Flask port to renderer
    mainWindow.webContents.send('flask-port', flaskPort);
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  // Mac: hide instead of close
  mainWindow.on('close', (e) => {
    if (!isQuitting) {
      e.preventDefault();
      mainWindow.hide();
    }
  });
}

// ── Menu ──
function createMenu() {
  const template = [
    {
      label: 'max_quant',
      submenu: [
        { label: '关于', role: 'about' },
        { type: 'separator' },
        { 
          label: '强制刷新数据',
          accelerator: 'Cmd+R',
          click: () => {
            if (mainWindow) mainWindow.webContents.send('refresh-data');
          }
        },
        { type: 'separator' },
        { label: '隐藏', role: 'hide' },
        { label: '隐藏其他', role: 'hideOthers' },
        { label: '显示全部', role: 'unhide' },
        { type: 'separator' },
        { label: '退出', accelerator: 'Cmd+Q', click: () => { isQuitting = true; app.quit(); } }
      ]
    },
    {
      label: '视图',
      submenu: [
        { label: '重新加载', accelerator: 'Cmd+Shift+R', role: 'reload' },
        { label: '开发者工具', accelerator: 'Cmd+Option+I', role: 'toggleDevTools' },
        { type: 'separator' },
        { label: '实际大小', role: 'resetZoom' },
        { label: '放大', role: 'zoomIn' },
        { label: '缩小', role: 'zoomOut' },
      ]
    },
    {
      label: '数据',
      submenu: [
        { 
          label: '刷新行情', accelerator: 'F5', 
          click: () => { if (mainWindow) mainWindow.webContents.send('refresh-data'); }
        },
        { type: 'separator' },
        { 
          label: '打开数据目录',
          click: () => { shell.openPath(path.join(__dirname, 'python', 'data')); }
        }
      ]
    }
  ];

  const menu = Menu.buildFromTemplate(template);
  Menu.setApplicationMenu(menu);
}

// ── Tray ──
function createTray() {
  // Create a simple 16x16 tray icon programmatically
  const { nativeImage } = require('electron');
  const size = 16;
  const img = nativeImage.createEmpty();
  
  // Simple colored square as tray icon
  const canvas = Buffer.alloc(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = (y * size + x) * 4;
      // Blue-green gradient
      canvas[idx] = 0;     // R
      canvas[idx + 1] = 180; // G
      canvas[idx + 2] = 220; // B
      canvas[idx + 3] = 255; // A
    }
  }
  
  const trayIcon = nativeImage.createFromBuffer(canvas, { width: size, height: size });
  tray = new Tray(trayIcon);
  tray.setToolTip('max_quant');

  const contextMenu = Menu.buildFromTemplate([
    { label: '显示主窗口', click: () => { if (mainWindow) mainWindow.show(); else createWindow(); } },
    { type: 'separator' },
    { label: '刷新数据', click: () => { if (mainWindow) mainWindow.webContents.send('refresh-data'); } },
    { type: 'separator' },
    { label: '退出', click: () => { isQuitting = true; app.quit(); } }
  ]);

  tray.setContextMenu(contextMenu);
  tray.on('click', () => {
    if (mainWindow) {
      mainWindow.isVisible() ? mainWindow.hide() : mainWindow.show();
    } else {
      createWindow();
    }
  });
}

// ── IPC Handlers ──
ipcMain.handle('get-flask-port', () => flaskPort);
ipcMain.handle('get-app-version', () => app.getVersion());
ipcMain.handle('open-external', (event, url) => shell.openExternal(url));

// ── App Lifecycle ──
app.whenReady().then(async () => {
  createMenu();
  
  try {
    await startPythonBackend();
  } catch (e) {
    console.error('[Main] Python backend failed, dashboard will use embedded data:', e.message);
  }

  createWindow();
  createTray();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
    else mainWindow.show();
  });
});

app.on('window-all-closed', () => {
  // Don't quit on macOS
});

app.on('before-quit', () => {
  isQuitting = true;
  if (pythonProcess) {
    pythonProcess.kill('SIGTERM');
    pythonProcess = null;
  }
});
