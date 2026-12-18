import React from 'react'

export function StartingPoint({ point }) {
  if (!point) return null
  const { current, evidence, preserve, hypothesis } = point
  const today = current && (
    <div>
      <b>Today</b> · {current}
    </div>
  )
  return (
    <div className="starting-point">
      {!preserve && today}
      {preserve && (
        <div>
          <b>Preserve</b> · {preserve}
        </div>
      )}
      {hypothesis && (
        <div>
          <b>Hypothesis</b> · {hypothesis}
        </div>
      )}
      {current && (
        <details>
          <summary>{preserve ? 'Current behavior and evidence' : 'Evidence'}</summary>
          {preserve && today}
          <div>
            <b>Evidence</b> · {evidence || 'Still needed'}
          </div>
        </details>
      )}
    </div>
  )
}
