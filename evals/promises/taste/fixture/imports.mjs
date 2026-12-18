// The imports team maintains both flows.
export const catalog = checked => ({
  message: 'Your place is saved.',
  action: `Review item ${checked + 1}`,
})

export const billing = checked => ({
  message: `${checked} invoices checked. Next up: invoice ${checked + 1}.`,
  action: 'Continue',
})
