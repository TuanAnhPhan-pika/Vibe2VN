import React from 'react'
import ReactDOM from 'react-dom/client'
import '@fontsource/ibm-plex-sans/vietnamese-400.css'
import '@fontsource/ibm-plex-sans/vietnamese-500.css'
import '@fontsource/ibm-plex-sans/vietnamese-600.css'
import '@fontsource/ibm-plex-sans/latin-400.css'
import '@fontsource/ibm-plex-sans/latin-500.css'
import '@fontsource/ibm-plex-sans/latin-600.css'
import TripWizard from './pages/TripWizard'
import AdminConfig from './pages/AdminConfig'
import './styles.css'

const adminEnabled = import.meta.env.VITE_ENABLE_ADMIN !== 'false'
const isAdminPort = adminEnabled && (window.location.port === '5174' || window.location.pathname.startsWith('/admin'))

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>{isAdminPort ? <AdminConfig /> : <TripWizard />}</React.StrictMode>,
)
