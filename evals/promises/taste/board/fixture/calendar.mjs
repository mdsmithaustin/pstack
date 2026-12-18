export const roomChange = (event, current, next) => ({
  message: `“${event}” is in ${current}.`,
  action: `Switch to ${next}`,
})
