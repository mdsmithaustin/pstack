import React from 'react'

const src = hash => 'references/' + hash + '.png'

// Compare the rendered pixels locally and enlarge the area that changed.
async function pixels(source) {
  const image = new Image()
  image.src = source
  await image.decode()
  const { width, height } = image
  if (width * height > 2000000) throw Error('Use the full previews')
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  ctx.drawImage(image, 0, 0)
  return { image, width, height, data: new Uint32Array(ctx.getImageData(0, 0, width, height).data.buffer) }
}

function bounds(a, b) {
  if (a.width !== b.width || a.height !== b.height) return
  let left = a.width, right = -1, top = a.height, bottom = -1
  for (let i = 0; i < a.data.length; i++) {
    if (a.data[i] === b.data[i]) continue
    const x = i % a.width, y = Math.floor(i / a.width)
    left = Math.min(left, x)
    right = Math.max(right, x)
    top = Math.min(top, y)
    bottom = Math.max(bottom, y)
  }
  if (right < 0) return
  const x = Math.max(0, left - 62), y = Math.max(0, top - 24)
  return [x, y, Math.min(a.width, right + 63) - x, Math.min(a.height, bottom + 25) - y]
}

export function FrameChange({ before, after, images, url }) {
  const [crop, setCrop] = React.useState()
  React.useEffect(() => {
    if (!images[before] || !images[after]) return
    let active = true
    Promise.all([pixels(images[before]), pixels(images[after])]).then(([a, b]) => {
      const area = bounds(a, b)
      if (!active || !area) return
      setCrop([a, b].map(({ image }) => {
        const canvas = document.createElement('canvas')
        canvas.width = area[2]
        canvas.height = area[3]
        canvas.getContext('2d').drawImage(image, ...area, 0, 0, canvas.width, canvas.height)
        return canvas.toDataURL()
      }))
    }).catch(() => {}) // The full images remain available if cropping is unavailable.
    return () => { active = false }
  }, [before, after, images])
  return (
    <div className="frame-diff">
      {[before, after].map((hash, i) => (
        <a key={hash} href={i ? url : src(hash)} target="_blank" rel="noopener noreferrer">
          {i ? 'Open latest in Figma' : 'Previous draft'} ↗
          <img src={crop?.[i] || src(hash)} alt={(i ? 'Latest' : 'Previous') + (crop ? ' changed area' : ' frame')} />
        </a>
      ))}
    </div>
  )
}
