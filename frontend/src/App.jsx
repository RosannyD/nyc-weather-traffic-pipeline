import { useState, useEffect, useCallback } from 'react'

import {
  TrainFront,
  RefreshCw,
  Wifi,
  WifiOff
} from 'lucide-react'

import './App.css'
import TableauDashboard from './TableauDashboard'
import LiveForecast from './LiveForecast'

const dashboardUrls = {
  'Six-Hour Forecast':
    'https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/NYCTrafficForecasts/Six-Hourforecast',

  'A/B Testing':
    'https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/NYCTrafficABtesting/ABTestingNYCTrafficPrediction',

  'Rainfall Analysis':
    'https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/ImpactofRainonNYCTraffic/ImpactofRainfallonNYCTransportation_',

  'Snowfall Analysis':
    'https://us-east-1.online.tableau.com/t/nurulhuda93-9hlx4e6b/views/ImpactofRainonNYCTraffic/Dashboard1'
}

function App() {

  const [activePage, setActivePage] = useState('Six-Hour Forecast')
  const [connected, setConnected] = useState(false)
  const [running, setRunning] = useState(false)
  const [status, setStatus] = useState('Ready')
  const [lastUpdated, setLastUpdated] = useState(null)
  const [predictions, setPredictions] = useState([])
  const [forecastError, setForecastError] = useState('')

  const mode = 'historical'

  const [historicalStart, setHistoricalStart] =
    useState('2026-12-11T06:00')

  const pages = Object.keys(dashboardUrls)

  const controlStyle = {
    background: '#1e293b',
    color: '#ffffff',
    padding: '12px',
    border: '1px solid #475569',
    borderRadius: '8px',
    fontSize: '15px'
  }

  // Retrieve saved predictions
  const loadForecast = useCallback(async () => {

    try {

      const response = await fetch('/forecast', {
        cache: 'no-store'
      })

      if (!response.ok) {
        throw new Error('Unable to load predictions')
      }

      const data = await response.json()

      setPredictions(data.predictions)
      setForecastError('')

    } catch (error) {

      setForecastError(error.message)
      console.error(error)

    }

  }, [])

  useEffect(() => {

    loadForecast()

  }, [loadForecast])

  // WebSocket connection
  useEffect(() => {

    const protocol =
      window.location.protocol === 'https:' ? 'wss:' : 'ws:'

    const socket = new WebSocket(
      `${protocol}//${window.location.host}/ws`
    )

    socket.onopen = () => {

      setConnected(true)
      loadForecast()

    }

    socket.onclose = () => setConnected(false)

    socket.onerror = () => setConnected(false)

    socket.onmessage = (event) => {

      const data = JSON.parse(event.data)

      console.log('WebSocket message:', data)

      if (data.status === 'running') {

        setRunning(true)
        setStatus(data.message)

      }

      if (data.status === 'success') {

        setRunning(false)
        setStatus(data.message)
        setLastUpdated(data.updated_at)

        loadForecast()

      }

      if (data.status === 'error') {

        setRunning(false)
        setStatus(data.message)

        loadForecast()

      }

    }

    return () => socket.close()

  }, [loadForecast])

  // Execute forecasting pipeline
  async function refreshForecast() {

    if (mode === 'historical' && !historicalStart) {

      setStatus('Select a historical start time.')
      return

    }

    setRunning(true)
    setStatus('Updating forecasts...')

    try {

      const response = await fetch('/refresh', {

        method: 'POST',

        headers: {
          'Content-Type': 'application/json'
        },

        body: JSON.stringify({
          start: mode === 'historical'
            ? historicalStart
            : null
        })

      })

      const data = await response.json()

      if (!response.ok || data.status === 'error') {

        throw new Error(
          data.detail || 'Pipeline failed'
        )

      }

      setStatus(data.message)
      setLastUpdated(data.updated_at)

      await loadForecast()

    } catch (error) {

      setStatus(error.message)

      await loadForecast()

    } finally {

      setRunning(false)

    }

  }

  // Determine the actual displayed forecast window
  const timestamps = [
    ...new Set(predictions.map(row => row.time_nyc))
  ].sort()

  const currentNYCTime = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'America/New_York',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23'
  }).format(new Date())

  const historicalDisplay =
    timestamps.length > 0 &&
    timestamps[0].replace('T', ' ') <= currentNYCTime

  return (

    <div className="app">

      <header className="header">

        <TrainFront size={36} />

        <div>

          <h1>NYC Transit Intelligence</h1>

          <p>Weather & Transportation Analytics</p>

        </div>

        <div
          className="connection-status"
          style={{
            marginLeft: 'auto',
            color: connected ? '#4ade80' : '#f87171',
            display: 'flex',
            alignItems: 'center',
            gap: '8px'
          }}
        >

          {connected ? <Wifi /> : <WifiOff />}

          {connected ? 'Connected' : 'Disconnected'}

        </div>

      </header>

      {/* Project metrics */}
      <section className="metrics">

        <div className="metric">

          <p>Boroughs Covered</p>

          <h2>
            {new Set(predictions.map(row => row.borough)).size}
          </h2>

        </div>

        <div className="metric">

          <p>Forecast Window</p>

          <h2>{timestamps.length} Hours</h2>

        </div>

        <div className="metric">

          <p>Hourly Predictions</p>

          <h2>
            {predictions.filter(
              row => Number.isFinite(row.predicted_B)
            ).length}
          </h2>

        </div>

        <div className="metric">

          <p>Model B R²</p>

          <h2>78.55%</h2>

        </div>

      </section>

      {forecastError && (

        <p style={{ color: '#f87171' }}>
          {forecastError}
        </p>

      )}
      {historicalDisplay && (
      <p style={{ color: '#fbbf24', fontSize: '13px' }}>
        Displaying previously generated predictions
      </p>
      )}

      <LiveForecast predictions={predictions} />

      {/* Forecast controls */}
      <section style={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: '15px',
        background: 'rgba(15, 23, 42, 0.9)',
        padding: '20px',
        borderRadius: '12px',
        marginTop: '20px',
        color: '#ffffff'
      }}>

        <label>Forecast Mode:</label>

        <span style={controlStyle}>
          Historical Demonstration
        </span>
        {mode === 'historical' && (

          <>

            <label>Start Time (ET):</label>

            <input
              type="datetime-local"
              value={historicalStart}
              onChange={event =>
                setHistoricalStart(event.target.value)
              }
              disabled={running}
              step="3600"
              style={controlStyle}
            />

          </>

        )}

        <button
          className="refresh-button"
          onClick={refreshForecast}
          disabled={running || !connected}
        >

          <RefreshCw
            size={18}
            className={running ? 'spinning' : ''}
          />

          {running
            ? 'Updating...'
            : mode === 'historical'
              ? 'Generate Predictions'
              : 'Refresh Forecast'}

        </button>

      </section>

      {/* Pipeline status */}
      <footer className="footer">

        <div style={{
          background: 'rgba(15, 23, 42, 0.9)',
          padding: '15px',
          borderRadius: '10px',
          color: '#ffffff'
        }}>

          <p>Pipeline Status: {status}</p>

          <p>

            Last Updated: {
              lastUpdated
                ? new Date(lastUpdated).toLocaleString(
                    'en-US',
                    { timeZone: 'America/New_York' }
                  ) + ' ET'
                : 'No updates this session'
            }

          </p>

        </div>

      </footer>

      {/* Tableau Analytics Center */}
      <section className="dashboard">

        <h2>Tableau Analytics Center</h2>

        <p>
          Explore detailed transportation and weather analytics.
        </p>

        <nav className="navigation">

          {pages.map(page => (

            <button
              key={page}
              className={activePage === page ? 'active' : ''}
              onClick={() => setActivePage(page)}
            >

              {page}

            </button>

          ))}

        </nav>

        <div className="tableau-container">

          <TableauDashboard
            key={activePage}
            url={dashboardUrls[activePage]}
          />

        </div>

      </section>

    </div>

  )

}

export default App