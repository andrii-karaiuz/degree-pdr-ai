import { defineConfig, loadEnv, searchForWorkspaceRoot } from 'vite';
import react from '@vitejs/plugin-react';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const contentPolicy = [
  "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: https://i.ytimg.com", 'frame-src https://www.youtube-nocookie.com',
  "connect-src 'self'", "object-src 'none'", "base-uri 'none'",
].join('; ');

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const proxy = { '/api': { target: env.API_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: true } };
  return {
    plugins: [react(), mode==='android' ? {
      name:'android-shell',
      transformIndexHtml: html => html.replace(/\s*<link rel="manifest"[^>]*>/,'')
    } : {
      name: 'pdr-offline-shell',
      apply: 'build',
      generateBundle(_options,bundle){
        const logo = '/brand/steering-wheel.svg';
        const files=['/index.html','/manifest.webmanifest',logo,'/brand/app-192.png','/brand/app-512.png',
          ...Object.keys(bundle).filter(name=>name.startsWith('assets/')).map(name=>'/'+name)];
        const template=readFileSync(new URL('./src/sw-template.js',import.meta.url),'utf8');
        const version=createHash('sha256').update(JSON.stringify(files)).update(template)
          .update(readFileSync(new URL(`./public${logo}`,import.meta.url))).digest('hex').slice(0,12);
        this.emitFile({type:'asset',fileName:'sw.js',source:template.replace('__PDR_CACHE__',JSON.stringify('pdr-shell-'+version))
          .replace('__PDR_SHELL__',JSON.stringify(files))});
      },
    }, {
      name: 'production-content-policy',
      apply: 'build',
      transformIndexHtml: () => [{tag:'meta', attrs:{'http-equiv':'Content-Security-Policy', content:(mode==='android'?contentPolicy.replace("img-src 'self' data:","img-src 'self' data: blob:"):contentPolicy) + (mode==='google-play'||mode==='android' ? "; form-action 'self'" : "; form-action 'self' https://www.liqpay.ua/api/3/checkout")}, injectTo:'head-prepend'}],
    }],
    server: { host: '127.0.0.1', port: 5173, strictPort: true, proxy,
      fs: { allow: [searchForWorkspaceRoot(process.cwd()),fileURLToPath(new URL('../shared',import.meta.url))] } },
    preview: { host: '127.0.0.1', port: 4173, strictPort: true, proxy },
    test: { environment: 'jsdom', setupFiles: './src/test/setup.ts', css: true },
  };
});
