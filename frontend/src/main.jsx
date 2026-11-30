import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';

// Apply a saved light/dark choice before the first paint so the window never
// flashes the other theme. "system" (no attribute) follows the OS.
try {
  const theme = localStorage.getItem('simpld.theme');
  if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
} catch { /* Storage may be unavailable. */ }

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
