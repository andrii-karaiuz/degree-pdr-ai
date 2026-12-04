import React from 'react';
import ReactDOM from 'react-dom/client';
import { SessionGate } from './components/SessionGate';
import './styles.css';
import './redesign.css';
import './categories.css';
import './screens.css';
import './learning.css';
import './carousel.css';
import './header.css';
import './exam.css';
import './theory.css';
import './search-settings.css';
import './cabinet.css';
import './appearance.css';
import './auth.css';
import './notifications.css';

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><SessionGate /></React.StrictMode>);

if(import.meta.env.PROD && !navigator.userAgent.includes('PDRAndroid/') && 'serviceWorker' in navigator){
  window.addEventListener('load',()=>{void navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'}).catch(()=>{/* Online learning remains available. */});});
}
