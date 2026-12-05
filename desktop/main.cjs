const { app, BrowserWindow, Menu, clipboard, dialog, shell } = require('electron');
const { execFileSync } = require('node:child_process');
const { basename, dirname, resolve } = require('node:path');
const { ORIGIN, httpsUrl, mailDestination } = require('./links.cjs');

app.setName('Тести ПДР України');
app.setAppUserModelId('com.squirrel.DegreePdrAi.PDR-Ukraine');

function handleInstallerEvent() {
  if (!app.isPackaged) return false;
  const action = {
    '--squirrel-install': '--createShortcut', '--squirrel-updated': '--createShortcut',
    '--squirrel-uninstall': '--removeShortcut', '--squirrel-obsolete': null,
  };
  const event = process.argv[1];
  if (!Object.hasOwn(action,event)) return false;
  if (action[event]) {
    try {
      execFileSync(resolve(dirname(process.execPath),'..','Update.exe'),
        [action[event],basename(process.execPath)],{windowsHide:true,stdio:'ignore',timeout:15000});
    } catch { /* A shortcut may already be absent after a partial uninstall. */ }
  }
  return true;
}

if (handleInstallerEvent() || !app.requestSingleInstanceLock()) app.quit();
else app.whenReady().then(createWindow);

let window;
app.on('second-instance', () => {
  if (!window) return;
  if (window.isMinimized()) window.restore();
  window.focus();
});
app.on('window-all-closed', () => app.quit());

function external(value) {
  const url = httpsUrl(value);
  if (url && (url.origin !== ORIGIN || !mailDestination(url.href))) {
    void shell.openExternal(url.href).catch(() => {});
  }
}

function createWindow() {
  window = new BrowserWindow({
    width: 1220, height: 850, minWidth: 355, minHeight: 525,
    webPreferences: { partition: 'persist:pdr-online', contextIsolation: true, sandbox: true,
      nodeIntegration: false, webSecurity: true, devTools: false },
  });
  const contents = window.webContents;
  contents.session.setPermissionRequestHandler((_contents, _permission, answer) => answer(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.on('will-attach-webview', event => event.preventDefault());
  contents.on('will-navigate', (event, value) => {
    if (httpsUrl(value)?.origin === ORIGIN) return;
    event.preventDefault();
    external(value);
  });
  contents.on('will-redirect', (event, value, _inPlace, mainFrame) => {
    if (mainFrame && httpsUrl(value)?.origin !== ORIGIN) event.preventDefault();
  });
  contents.setWindowOpenHandler(({ url }) => {
    if (httpsUrl(url)?.origin === ORIGIN) void window.loadURL(url).catch(() => {});
    else external(url);
    return { action: 'deny' };
  });
  const goHome = () => window.loadURL(ORIGIN).catch(() => {
    if (window.isDestroyed()) return;
    void dialog.showMessageBox(window, {
      type: 'info', title: 'Підключення', message: 'Для роботи застосунку потрібне підключення до інтернету.',
      buttons: ['Спробувати ще раз', 'Закрити'], cancelId: 1,
    }).then(({ response }) => { if (response === 0) void goHome(); else window.close(); });
  });
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: 'Застосунок', submenu: [
      { label: 'Відкрити посилання з листа', click: () => {
        const url = mailDestination(clipboard.readText());
        if (url) void window.loadURL(url).catch(() => {});
        else void dialog.showMessageBox(window, { type: 'info', title: 'Посилання з листа',
          message: 'Скопіюйте адресу посилання з листа підтвердження пошти або відновлення пароля.' });
      } },
      { label: 'Відкрити головну сторінку', click: () => void goHome() },
      { label: 'Вийти', role: 'quit' },
    ] },
    { label: 'Редагування', submenu: [{ role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    { label: 'Вигляд', submenu: [{ role: 'reload' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'resetZoom' }] },
  ]));
  void goHome();
}
