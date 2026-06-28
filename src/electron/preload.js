const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('quantApp', {
  // ── Flask Backend ──
  getFlaskPort: () => ipcRenderer.invoke('get-flask-port'),
  getAppVersion: () => ipcRenderer.invoke('get-app-version'),

  // ── Events from main process ──
  onRefreshData: (callback) => {
    ipcRenderer.on('refresh-data', () => callback());
  },
  onFlaskPort: (callback) => {
    ipcRenderer.on('flask-port', (event, port) => callback(port));
  },

  // ── Window Controls ──
  minimizeWindow: () => ipcRenderer.send('window-minimize'),
  maximizeWindow: () => ipcRenderer.send('window-maximize'),
  closeWindow: () => ipcRenderer.send('window-close'),

  // ── Shell ──
  openExternal: (url) => ipcRenderer.invoke('open-external', url),
});
