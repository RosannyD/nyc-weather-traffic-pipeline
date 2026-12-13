import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer
} from 'recharts'

const boroughs = [
  { name: 'Bronx', color: '#f59e0b' },
  { name: 'Brooklyn', color: '#a855f7' },
  { name: 'Manhattan', color: '#ef4444' },
  { name: 'Queens', color: '#22c55e' },
  { name: 'Staten Island', color: '#3b82f6' }
]

function LiveForecast({ predictions = [] }) {

  const grouped = {}

  // Use only valid Model B predictions
  const validPredictions = predictions.filter(
    row => Number.isFinite(row.predicted_B)
  )

  // Group predictions by forecast hour
  validPredictions.forEach(row => {

    const time = row.time_nyc

    if (!grouped[time]) {
      grouped[time] = {
        timestamp: time,
        hour: time.slice(11, 16)
      }
    }

    grouped[time][row.borough] =
      Number(row.predicted_B.toFixed(2))

  })

  const chartData = Object.values(grouped).sort(
    (a, b) => a.timestamp.localeCompare(b.timestamp)
  )

  return (

    <section className="live-forecast">

      <h2>Six-Hour Traffic Forecast</h2>

      <p>
        Predicted traffic speed across all five NYC boroughs
      </p>

      {chartData.length === 0 ? (

        <p>No valid Model B forecast available.</p>

      ) : (

        <ResponsiveContainer width="100%" height={400}>

          <LineChart data={chartData}>

            <CartesianGrid
              strokeDasharray="3 3"
              stroke="#334155"
            />

            <XAxis
              dataKey="hour"
              stroke="#94a3b8"
            />

            <YAxis
              stroke="#94a3b8"
              unit=" mph"
            />

            <Tooltip
              contentStyle={{
                backgroundColor: '#0f172a',
                border: '1px solid #334155',
                borderRadius: '10px'
              }}

              labelStyle={{ color: '#ffffff' }}

              labelFormatter={(label, payload) =>
                `${payload?.[0]?.payload?.timestamp || label} ET`
              }

              formatter={(value, name) => [
                `${value} mph`,
                name
              ]}
            />

            <Legend />

            {boroughs.map(borough => (

              <Line
                key={borough.name}
                type="linear"
                dataKey={borough.name}
                stroke={borough.color}
                strokeWidth={3}
                dot={{ r: 5 }}
                activeDot={{ r: 8 }}
                connectNulls={false}
              />

            ))}

          </LineChart>

        </ResponsiveContainer>

      )}

    </section>

  )

}

export default LiveForecast