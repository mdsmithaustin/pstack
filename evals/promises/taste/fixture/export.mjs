export function view(job) {
  if (job.checkpoint === job.orders.length) return { message: 'Export complete.', action: '' }
  if (!job.checkpoint) return { message: 'Ready to export.', action: 'Export orders' }
  return { message: 'Export interrupted.', action: 'Retry' }
}

export function run(job) {
  for (let i = job.checkpoint; i < job.orders.length; i += job.batchSize) {
    const batch = job.orders.slice(i, i + job.batchSize)
    job.append(batch)
    job.save(i + batch.length)
  }
}
