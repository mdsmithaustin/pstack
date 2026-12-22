export async function checkout(order: string) {
  return fetch("http://orders:8000/api/orders", {method: "POST", body: order});
}
export async function health() {
  return fetch("http://orders:8000/health");
}
