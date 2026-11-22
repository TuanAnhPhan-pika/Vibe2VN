import React from 'react'
import ReactDOM from 'react-dom/client'
import '@fontsource/ibm-plex-sans/vietnamese-400.css'
import '@fontsource/ibm-plex-sans/vietnamese-500.css'
import '@fontsource/ibm-plex-sans/vietnamese-600.css'
import '@fontsource/ibm-plex-sans/latin-400.css'
import '@fontsource/ibm-plex-sans/latin-500.css'
import '@fontsource/ibm-plex-sans/latin-600.css'
import TripWizard from './pages/TripWizard'
import './styles.css'

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><TripWizard /></React.StrictMode>)
