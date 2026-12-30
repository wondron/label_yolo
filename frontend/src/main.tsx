import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/base.css'
import './styles/parts.css'
import './styles/shell.css'
import './styles/pages.css'
import './styles/check.css'
import './styles/annotate.css'
import App from './App'

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
