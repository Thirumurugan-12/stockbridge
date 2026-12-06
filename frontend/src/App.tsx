import { useEffect, useState } from 'react'
import type { Health } from './api'
import { api } from './api'
import { PhcPage } from './PhcPage'
import { WarehousePage } from './WarehousePage'
import { ReceiptPage } from './ReceiptPage'
import { TopBar, navigate, parseRoute } from './shared'

export default function App() {
  const [route, setRoute] = useState(() => parseRoute(location.pathname))
  const [health, setHealth] = useState<Health | null>(null)
  const demo = new URLSearchParams(location.search).has('demo')

  useEffect(() => {
    const on = () => setRoute(parseRoute(location.pathname))
    window.addEventListener('popstate', on)
    if (location.pathname === '/') navigate('/phc')
    api.health().then(setHealth).catch(() => setHealth(null))
    return () => window.removeEventListener('popstate', on)
  }, [])

  const who = route.page === 'warehouse' ? 'DDW Tirupattur · R. Murugan, clerk' : 'PHC-014 Kandili · S. Kavitha, pharmacist'

  const reset = async () => {
    await api.reset()
    localStorage.removeItem('stockbridge.current')
    location.reload()
  }

  return (
    <div className={`app page-${route.page}`}>
      <a className="skip" href="#main">Skip to the work area</a>
      <TopBar route={route} who={who} onReset={reset} />
      <div id="main">
        {route.page === 'phc' && <PhcPage health={health} demo={demo} />}
        {route.page === 'warehouse' && <WarehousePage />}
        {route.page === 'receipt' && <ReceiptPage id={route.id} />}
      </div>
    </div>
  )
}
