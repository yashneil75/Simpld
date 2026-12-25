import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import { applyTheme, savedTheme } from './theme.js';
import './styles/index.css';

// Before the first paint, so the window never flashes the other theme.
applyTheme(savedTheme());

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
