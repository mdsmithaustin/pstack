import React from 'react'

export function StartingPoint({ point }) {
  if (!point) return null
  return (
    <details className="starting-point">
      <summary>
        {point.current
          ? point.hypothesis
            ? 'Existing behavior and new assumption'
            : 'What must still work?'
          : 'What are we assuming?'}
      </summary>
      {point.current && (
        <p>
          <b>Today</b> · {point.current}
        </p>
      )}
      {point.current && (
        <p>
          <b>Evidence</b> · {point.evidence || 'Still needed'}
        </p>
      )}
      {point.preserve && (
        <p>
          <b>Preserve</b> · {point.preserve}
        </p>
      )}
      {point.hypothesis && (
        <p>
          <b>To test</b> · {point.hypothesis}
        </p>
      )}
    </details>
  )
}
