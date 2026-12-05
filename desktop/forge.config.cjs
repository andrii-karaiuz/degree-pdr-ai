module.exports = {
  packagerConfig: {
    asar: true,
    executableName: 'PDR-Ukraine',
    ignore: [/^\/out(?:\/|$)/, /^\/test(?:\/|$)/, /^\/forge\.config\.cjs$/],
    win32metadata: { ProductName: 'Тести ПДР України' },
  },
  makers: [{ name: '@electron-forge/maker-squirrel', config: {
    name: 'DegreePdrAi', setupExe: 'PDR-Windows-Setup.exe', noMsi: true,
  } }],
};
