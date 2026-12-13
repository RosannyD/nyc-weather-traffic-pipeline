import '@tableau/embedding-api';

import { useEffect, useRef } from 'react'

function TableauDashboard({ url }) {
  const containerRef = useRef(null)

  useEffect(() => {
    const container = containerRef.current

    const script = document.createElement('script')
    script.type = 'module'
    script.src =
      'https://us-east-1.online.tableau.com/javascripts/api/tableau.embedding.3.latest.min.js'

    const viz = document.createElement('tableau-viz')

    viz.setAttribute('src', url)
    viz.setAttribute('width', '1000')
    viz.setAttribute('height', '840')
    viz.setAttribute('hide-tabs', '')
    viz.setAttribute('toolbar', 'bottom')

    container.appendChild(script)
    container.appendChild(viz)

    return () => {
      container.replaceChildren()
    }
  }, [url])

  return <div ref={containerRef} />
}

export default TableauDashboard