import fs from 'node:fs'
export function palette(root) {
  const dir = root + '/runtime/excalidraw-libraries'
  fs.mkdirSync(dir, { recursive: true })
  const names = [
    'Retry queue',
    'Dead letter queue',
    'Delivery event',
    'Order record',
    'Access check',
    'Review state',
  ]
  const libraryItems = names.map((name, i) => {
    const common = {
      x: 0,
      y: 0,
      angle: 0,
      strokeColor: '#145848',
      backgroundColor: '#e2f3e9',
      fillStyle: 'solid',
      strokeWidth: 2,
      strokeStyle: 'solid',
      roughness: 0,
      opacity: 100,
      groupIds: ['group' + i],
      version: 1,
      versionNonce: i + 1,
      isDeleted: false,
      boundElements: [],
      seed: 101 + i,
    }
    return {
      id: 'domain' + i,
      name,
      status: 'published',
      created: 1,
      elements: [
        { ...common, type: 'rectangle', width: 222, height: 62, id: 'rect' + i },
        {
          ...common,
          id: 'label' + i,
          x: 12,
          y: 18,
          width: 198,
          height: 25,
          backgroundColor: 'transparent',
          type: 'text',
          text: name,
          originalText: name,
          fontFamily: 2,
          fontSize: 18,
          textAlign: 'center',
          verticalAlign: 'top',
          lineHeight: 1.25,
        },
      ],
    }
  })
  fs.writeFileSync(
    dir + '/warehouse.excalidrawlib',
    JSON.stringify({ type: 'excalidrawlib', version: 2, libraryItems }),
  )
}
